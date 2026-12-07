"""Pinned DEX entry instrumentation; no heuristic opcode/string replacement."""
from __future__ import annotations
import hashlib
import struct
import zlib


def uleb(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128); value >>= 7
    result.append(value)
    return bytes(result)


class Dex:
    def __init__(self, data):
        self.data = bytearray(data)
        if data[:4] != b'dex\n': raise ValueError('Not a standard DEX')
        self.strings = []
        for i in range(self.u32(56)):
            pos = self.u32(self.u32(60) + 4*i)
            _, pos = self.leb(pos)
            self.strings.append(bytes(self.data[pos:self.data.index(0, pos)]).decode('utf-8', 'replace'))
        self.types = [self.strings[self.u32(self.u32(68)+4*i)] for i in range(self.u32(64))]
        self.protos = []
        for i in range(self.u32(72)):
            pos = self.u32(76)+12*i; args = self.u32(pos+8)
            params = '' if not args else ''.join(self.types[self.u16(args+4+2*j)] for j in range(self.u32(args)))
            self.protos.append('('+params+')'+self.types[self.u32(pos+4)])
        self.methods = []
        for i in range(self.u32(88)):
            cls, proto, name = struct.unpack_from('<HHI', self.data, self.u32(92)+8*i)
            self.methods.append(self.types[cls]+'->'+self.strings[name]+self.protos[proto])
        self.fields = []
        for i in range(self.u32(80)):
            cls, kind, name = struct.unpack_from('<HHI', self.data, self.u32(84)+8*i)
            self.fields.append(self.types[cls]+'->'+self.strings[name]+':'+self.types[kind])

    def u16(self, pos): return struct.unpack_from('<H', self.data, pos)[0]
    def u32(self, pos): return struct.unpack_from('<I', self.data, pos)[0]
    def put32(self, pos, value): struct.pack_into('<I', self.data, pos, value)

    def leb(self, pos, signed=False):
        value = shift = 0
        for _ in range(5):
            byte = self.data[pos]; pos += 1; value |= (byte & 127) << shift; shift += 7
            if not byte & 128:
                if signed and byte & 64: value -= 1 << shift
                return value, pos
        raise ValueError('Invalid LEB128')

    def classes(self):
        for i in range(self.u32(96)):
            definition = self.u32(100)+32*i; pos = self.u32(definition+24)
            if not pos: continue
            sizes = []
            for _ in range(4): value, pos = self.leb(pos); sizes.append(value)
            fields = []
            for _ in range(sizes[0]+sizes[1]):
                delta, pos = self.leb(pos); access, pos = self.leb(pos); fields.append((delta, access))
            groups = []
            for count in sizes[2:]:
                methods = []; index = 0
                for _ in range(count):
                    delta, pos = self.leb(pos); index += delta
                    access, pos = self.leb(pos); code, pos = self.leb(pos)
                    methods.append([delta, access, code, index])
                groups.append(methods)
            yield definition, sizes, fields, groups

    def map_entries(self):
        offset = self.u32(52)
        return [struct.unpack_from('<HHII', self.data, offset+4+12*i) for i in range(self.u32(offset))]

    def member_groups(self):
        """Class order and per-class member order used by hidden API metadata."""
        definitions = {row[0]:row for row in self.classes()}
        for i in range(self.u32(96)):
            definition = self.u32(100)+32*i
            names = []
            if definition in definitions:
                _, sizes, fields, groups = definitions[definition]
                cursor = 0
                for count in sizes[:2]:
                    index = 0
                    for delta, access in fields[cursor:cursor+count]:
                        index += delta; names.append(self.fields[index])
                    cursor += count
                names.extend(self.methods[m[3]] for group in groups for m in group)
            yield names

    def hidden_api(self):
        entries = [entry for entry in self.map_entries() if entry[0] == 0xf000]
        if not entries: return {}
        base = entries[0][3]; result = {}
        for i, names in enumerate(self.member_groups()):
            offset = self.u32(base+4+4*i)
            pos = base+offset
            for name in names:
                flag = 0
                if offset: flag, pos = self.leb(pos)
                result[name] = flag
        return result

    def finish(self):
        self.put32(32, len(self.data)); self.put32(104, len(self.data)-self.u32(108))
        self.data[12:32] = hashlib.sha1(self.data[32:]).digest()
        self.put32(8, zlib.adler32(self.data[12:]) & 0xffffffff)
        return bytes(self.data)

    def restore_hidden_api(self, flags):
        """D8 discards boot hidden-API flags; restore them by member identity."""
        entries = self.map_entries()
        mapping = self.u32(52)
        # D8 places map_list at EOF. Replace that section rather than leaving
        # its nonzero bytes in the padding before the new hidden-API section.
        if mapping+4+12*len(entries) != len(self.data) or any(entry[3] > mapping for entry in entries):
            raise ValueError('Expected a final D8 map_list; refuse to relocate unknown sections')
        if any(entry[0] == 0xf000 for entry in entries):
            raise ValueError('Hidden API metadata already exists; normalize through D8 first')
        entries = [entry for entry in entries if entry[0] != 0x1000]
        del self.data[mapping:]
        while len(self.data) % 4: self.data.append(0)
        base = len(self.data); groups = list(self.member_groups())
        section = bytearray(4+4*len(groups))
        for i, names in enumerate(groups):
            if not names: continue
            struct.pack_into('<I', section, 4+4*i, len(section))
            for name in names: section.extend(uleb(flags.get(name, 0)))
        struct.pack_into('<I', section, 0, len(section))
        self.data.extend(section)
        while len(self.data) % 4: self.data.append(0)
        mapping = len(self.data)
        entries.extend([(0xf000, 0, 1, base), (0x1000, 0, 1, mapping)])
        entries.sort(key=lambda entry:entry[3])
        self.data.extend(struct.pack('<I', len(entries)))
        for entry in entries: self.data.extend(struct.pack('<HHII', *entry))
        self.put32(52, mapping)
        data = self.finish()
        restored = Dex(data).hidden_api()
        if any(restored.get(name) != flag for name, flag in flags.items()):
            raise ValueError('Hidden API policy changed')
        return data

    def prepend(self, code, words):
        if len(words) % 2: raise ValueError('Prefix must preserve payload alignment')
        regs, ins, outs, tries, debug, count = struct.unpack_from('<HHHHII', self.data, code)
        body = bytes(self.data[code+16:code+16+2*count]); extra = len(words)
        result = bytearray(struct.pack('<HHHHII', regs, ins, max(outs, 2), tries, 0, count+extra))
        result.extend(struct.pack('<'+'H'*extra, *words)); result.extend(body)
        if tries:
            if (count+extra) % 2: result.extend(b'\0\0')
            try_start = code+16+2*count+(2 if count % 2 else 0)
            handlers = try_start+8*tries
            size, pos = self.leb(handlers)
            encoded = bytearray(uleb(size)); offsets = {}
            for _ in range(size):
                offsets[pos-handlers] = len(encoded)
                start = pos; length, pos = self.leb(pos, signed=True)
                encoded.extend(self.data[start:pos])
                for _ in range(abs(length)):
                    kind, pos = self.leb(pos); address, pos = self.leb(pos)
                    encoded.extend(uleb(kind)); encoded.extend(uleb(address+extra))
                if length <= 0:
                    address, pos = self.leb(pos); encoded.extend(uleb(address+extra))
            for i in range(tries):
                start, length, offset = struct.unpack_from('<IHH', self.data, try_start+8*i)
                result.extend(struct.pack('<IHH', start+extra, length, offsets[offset]))
            result.extend(encoded)
        return result

    def instrument(self, prefixes):
        """Append code/class_data; a final D8 pass normalizes the map and sections."""
        pending = dict(prefixes); touched = []
        classes = list(self.classes())
        for definition, sizes, fields, groups in classes:
            changed = False
            for group in groups:
                for method in group:
                    name = self.methods[method[3]]
                    if name not in pending: continue
                    if not method[2]: raise ValueError('Target has no code: '+name)
                    words = pending.pop(name)(self, method[2])
                    item = self.prepend(method[2], words)
                    while len(self.data) % 4: self.data.append(0)
                    method[2] = len(self.data); self.data.extend(item)
                    touched.append(name); changed = True
            if changed:
                offset = len(self.data)
                self.data.extend(b''.join(uleb(v) for v in sizes))
                for delta, access in fields: self.data.extend(uleb(delta)+uleb(access))
                for group in groups:
                    for delta, access, code, index in group:
                        self.data.extend(uleb(delta)+uleb(access)+uleb(code))
                self.put32(definition+24, offset)
        if pending: raise ValueError('Missing methods: '+', '.join(pending))
        # This intermediate keeps the original index map (in particular method
        # handles/call-sites). D8 follows class_data/code offsets and emits a
        # fresh canonical map on the mandatory final normalization pass.
        return self.finish(), touched


def nio_prefix(dex, code):
    regs, ins = dex.u16(code), dex.u16(code+2)
    path, flags = regs-ins, regs-ins+1
    if flags > 15: raise ValueError('Unexpected NIO register layout')
    method = dex.methods.index('Lsun/nio/fs/HChangerNio;->redirect(Lsun/nio/fs/UnixPath;I)Lsun/nio/fs/UnixPath;')
    return [0x2071, method, path | flags << 4, 0x000c | path << 8]


def openat_prefix(dex, code):
    # openat(int dfd, byte[] path, int flags, int mode): param0=dfd, param1=path,
    # param2=flags. Replace the byte[] path with HChangerNio.redirectAt(path, flags).
    regs, ins = dex.u16(code), dex.u16(code+2)
    base = regs - ins
    path, flags = base+1, base+2
    if flags > 15: raise ValueError('Unexpected openat register layout')
    method = dex.methods.index('Lsun/nio/fs/HChangerNio;->redirectAt([BI)[B')
    return [0x2071, method, path | flags << 4, 0x000c | path << 8]


def sim_prefix(kind):
    def prefix(dex, code):
        if dex.u16(code)-dex.u16(code+2) < 1: raise ValueError('SIM target lacks a scratch register')
        # For iccid/imsi/phone try HChangerSim first (upgrade installs where old
        # HChangerTelephony is already present), then HChangerTelephony (fresh installs
        # where the new 8-method HChangerTelephony was injected).
        if kind in ('iccid', 'imsi', 'phone'):
            for cls in ('Landroid/util/HChangerSim;', 'Landroid/util/HChangerTelephony;'):
                sig = cls + '->' + kind + '()Ljava/lang/String;'
                if sig in dex.methods:
                    # Null means retain the original ROM behavior. Eight units preserve
                    # switch/array payload alignment; existing branches stay relative.
                    return [0x0071, dex.methods.index(sig), 0, 0x000c, 0x0038, 4, 0x0011, 0]
            raise ValueError('Neither HChangerSim nor HChangerTelephony has method: ' + kind)
        method = dex.methods.index('Landroid/util/HChangerTelephony;->'+kind+'()Ljava/lang/String;')
        return [0x0071, method, 0, 0x000c, 0x0038, 4, 0x0011, 0]
    return prefix


def wifi_prefix(dex, code):
    if dex.u16(code) - dex.u16(code+2) < 1: raise ValueError('WiFi target lacks a scratch register')
    method = dex.methods.index('Landroid/util/HChangerWifi;->getScanResults()Ljava/util/List;')
    return [0x0071, method, 0, 0x000c, 0x0038, 4, 0x0011, 0]


def sensor_prefix(dex, code):
    if dex.u16(code) - dex.u16(code+2) < 1: raise ValueError('Sensor target lacks a scratch register')
    method = dex.methods.index('Landroid/util/HChangerSensor;->getSensorList()Ljava/util/List;')
    return [0x0071, method, 0, 0x000c, 0x0038, 4, 0x0011, 0]


def camera_prefix(dex, code):
    if dex.u16(code) - dex.u16(code+2) < 1: raise ValueError('Camera target lacks a scratch register')
    method = dex.methods.index('Landroid/util/HChangerCamera;->getCameraIds()[Ljava/lang/String;')
    return [0x0071, method, 0, 0x000c, 0x0038, 4, 0x0011, 0]


def file_prefix(random_access=False):
    def prefix(dex, code):
        first = dex.u16(code)-dex.u16(code+2)+1  # constructor's File argument
        if first > 255: raise ValueError('Unexpected constructor registers')
        name = 'redirectRandomFile(Ljava/io/File;Ljava/lang/String;)Ljava/io/File;' if random_access else 'redirectFile(Ljava/io/File;)Ljava/io/File;'
        method = dex.methods.index('Lsun/nio/fs/HChangerNio;->'+name)
        count = 2 if random_access else 1
        return [0x0077 | count << 8, method, first, 0x000c | first << 8]
    return prefix
