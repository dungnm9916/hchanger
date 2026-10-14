from __future__ import annotations
import hashlib
import json
import re
import tempfile
from pathlib import Path
from .adb import DeviceError, quote
from .profile import properties, validate
from .storage import sha256, write_json

HASHES = {
    "framework/framework.jar": "df30e51c7d3142e20c60b024497401a58c928066adaebade3b2c0131b677a91e",
    "framework/services.jar": "50189effb34bdb24200b79e5782967c1b3e9b407c653fb53e66118ec59864328",
    "apex/com.android.wifi/javalib/framework-wifi.jar": "f6e321e02a85d1d2729de4ab3691c5b1a1481656a7f3d59e97cafbd8772455a3",
    "lib/libandroid_runtime.so": "da780ca2e88d302c06f03c596a00f4b336f328b20b463691759b270e0e11d503",
    "lib64/libandroid_runtime.so": "15f71d704ed9dcb9b6f5644dacd1445613cabe3b4ca1d85efdd0d33206363ecb",
    "lib/libpchanger_rt.so": "c2cbffbde45e2db6368e65ee42e3ca0be49447d2280602a2ae543eb2835ee157",
    "lib64/libpchanger_rt.so": "5dee4f01c3810a8279a59cf84d717cc77bb03908fc0a74fd6263253c977b8e1d"}
TARGETS = ["Utils/PchangerExtra.properties", "etc/PchangerExtra.properties",
           "etc/PchangerIdentity.properties", "build.prop", "system_ext/etc/build.prop"]


def build_properties(text, values):
    # Android derives base ro.product fields from partition fields only when absent.
    mapping={f'ro.product.{"name" if key=="product" else key}':value for key,value in values.items()
             if key in ('brand','manufacturer','model','product','device')}
    if 'fingerprint' in values:mapping['ro.build.fingerprint']=values['fingerprint']
    lines=[];seen=set()
    for line in text.splitlines():
        key=line.split('=',1)[0]
        match=re.fullmatch(r'ro\.product\.(?:(?:system|system_ext)\.)?(brand|manufacturer|model|name|device)',key)
        field='product' if match and match[1]=='name' else match[1] if match else None
        if key in mapping:line=key+'='+mapping[key];seen.add(key)
        elif field in values:line=key+'='+values[field]
        lines.append(line)
    for key,value in mapping.items():
        if key not in seen:lines.append(key+'='+value)
    return '\n'.join(lines)+'\n'


class Rom:
    def __init__(self, adb, store):
        self.adb, self.store = adb, store

    def mount(self, serial):
        self.adb.recovery(serial)
        self.adb.shell(serial, "set -e; b=/dev/block/platform/11120000.ufs/by-name/SYSTEM; "
                       "test -b $b; mkdir -p /system_root; "
                       "if ! grep -q ' /system_root ' /proc/mounts; then mount -t ext4 -o rw $b /system_root; fi; "
                       "src=$(awk '$2==\"/system_root\" {print $1}' /proc/mounts); "
                       "test \"$(readlink -f $src)\" = \"$(readlink -f $b)\"; "
                       "mount -o remount,rw /system_root; "
                       "grep -q '^org.elixir.version=2.0' /system_root/system/build.prop")
        for path, expected in HASHES.items():
            actual = self.adb.shell(serial, "sha256sum " + quote("/system_root/system/" + path)).split()[0]
            if actual != expected:
                raise DeviceError("ROM không khớp Extended: " + path)

    def backup(self, serial, mounted=False):
        if not mounted:
            self.mount(serial)
        folder, record = self.store.begin(serial, "profile", self.adb.inspect(serial))
        record["targets"] = []
        for name in TARGETS:
            remote = "/system_root/system/" + name
            exists = self.adb.shell(serial, "if test -f " + quote(remote) + "; then echo yes; fi") == "yes"
            entry = {"target": name, "exists": exists}
            if exists:
                local = folder / name
                self.adb.pull(serial, remote, local)
                entry["metadata"] = self.adb.shell(serial, "toybox stat -c '%u %g %a' " + quote(remote))
                labels = re.findall(r"u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?", self.adb.shell(serial, "ls -Zd " + quote(remote)))
                entry["label"] = labels[0] if len(labels) == 1 else ''
                if not re.fullmatch(r"\d+ \d+ [0-7]{3,4}", entry["metadata"]) or not re.fullmatch(
                        r"[A-Za-z0-9_:]+", entry["label"]):
                    raise DeviceError("Không đọc được metadata để rollback")
            record["targets"].append(entry)
        write_json(folder / "snapshot.json", record["targets"])
        self.store.finish(folder, record)
        return folder

    def write_file(self, serial, target, data, metadata="0 0 644", label="u:object_r:system_file:s0"):
        if target not in TARGETS:
            raise ValueError("Target ngoài allowlist")
        self.adb.log('Ghi + readback: '+target)
        uid, gid, mode = metadata.split()
        if not re.fullmatch(r"\d+ \d+ [0-7]{3,4}", metadata) or not re.fullmatch(r"[A-Za-z0-9_:]+", label):
            raise ValueError("Metadata không hợp lệ")
        remote = "/system_root/system/" + target
        expected = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "payload"
            path.write_bytes(data)
            self.adb.push(serial, path, "/tmp/s9tool-payload")
        self.adb.shell(serial, f"set -e; test $(sha256sum /tmp/s9tool-payload | cut -d' ' -f1) = {expected}; "
                       f"mkdir -p {quote(str(Path(remote).parent).replace(chr(92), '/'))}; "
                       f"cp /tmp/s9tool-payload {quote(remote + '.s9tool-new')}; "
                       f"chown {uid}:{gid} {quote(remote + '.s9tool-new')}; chmod {mode} {quote(remote + '.s9tool-new')}; "
                       f"chcon {quote(label)} {quote(remote + '.s9tool-new')} >/tmp/s9tool-chcon.log 2>&1 || true; "
                       f"ls -Zd {quote(remote + '.s9tool-new')} | grep -q {quote(label)}; "
                       f"mv {quote(remote + '.s9tool-new')} {quote(remote)}; sync; "
                       f"test $(sha256sum {quote(remote)} | cut -d' ' -f1) = {expected}")

    def restore(self, serial, folder, boot=True, track=True):
        record = self.store.load(folder, serial, "profile")
        if json.loads((Path(folder)/'snapshot.json').read_text(encoding='utf-8')) != record['targets']:
            raise ValueError('Snapshot metadata không khớp manifest')
        self.mount(serial)
        # Restore-state is outside backup manifest integrity; use a sibling file.
        checkpoint = Path(folder).with_name(Path(folder).name + ".restore-state.json")
        write_json(checkpoint, {"serial": serial, "stage": "restoring"})
        for entry in record["targets"]:
            name = entry["target"]
            if name not in TARGETS:
                raise ValueError("Snapshot chứa target không hợp lệ")
            if entry["exists"]:
                self.write_file(serial, name, (Path(folder) / name).read_bytes(), entry["metadata"], entry["label"])
            else:
                self.adb.shell(serial, "rm -f " + quote("/system_root/system/" + name))
        write_json(checkpoint, {"serial": serial, "stage": "files-restored"})
        if boot:
            self.adb.android(serial)
        if track: self.store.restored(folder)
        write_json(checkpoint, {"serial": serial, "stage": "complete"})

    def apply(self, serial, profile):
        validate(profile)
        self.mount(serial)
        backup = self.backup(serial, mounted=True)
        state = backup.with_name(backup.name + ".change-state.json")
        write_json(state, {"serial": serial, "backup": str(backup), "stage": "writing", "profile": profile})
        try:
            ext = {"schema": "1", "revision": "s9tool", **profile.get("extended", {})}
            for name in TARGETS[:2]:
                self.write_file(serial, name, properties(ext))
            identity={**profile.get('identity',{})}
            if profile.get('build',{}).get('model'):identity['model']=profile['build']['model']
            if identity:
                self.write_file(serial,TARGETS[2],properties({'schema':'1',**identity}))
            if profile.get("build"):
                for name in TARGETS[3:]:
                    path = backup / name
                    if not path.exists():
                        continue
                    text = path.read_text(encoding="utf-8", errors="strict")
                    # Board/hardware remain physical; do not pretend unsupported mappings worked.
                    if set(profile["build"]) & {"board", "hardware"}:
                        raise ValueError("Build board/hardware chưa có writer đã xác minh")
                    self.write_file(serial,name,build_properties(text,profile['build']).encode())
            write_json(state, {"serial": serial, "backup": str(backup), "stage": "written", "profile": profile})
        except Exception:
            self.adb.log("Ghi lỗi; rollback về snapshot trước ChangeInfo")
            try:
                self.restore(serial, backup, boot=False)
                write_json(state, {"serial": serial, "backup": str(backup), "stage": "rolled-back"})
            except Exception as rollback_error:
                write_json(state, {"serial": serial, "backup": str(backup), "stage": "restore-required",
                                   "error": str(rollback_error)})
            raise
        # A boot failure retains a valid backup; never flash/write again automatically.
        self.adb.android(serial)
        write_json(state, {"serial": serial, "backup": str(backup), "stage": "boot-home-verified", "profile": profile})
        return backup
