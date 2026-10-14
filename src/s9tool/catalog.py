"""Import user-supplied factual model references; never bundle a vendor catalog."""
from __future__ import annotations
import json
import re
import zipfile
from pathlib import Path
from .profile import validate


def unescape(value):
    def replace(match):
        token = match[1]
        if token.startswith('u'): return chr(int(token[1:], 16))
        return {'n':'\n','r':'\r','t':'\t','f':'\f'}.get(token, token)
    return re.sub(r'\\(u[0-9a-fA-F]{4}|.)', replace, value)


def import_catalog(path):
    path = Path(path)
    if path.suffix.lower() == '.json':
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, list): raise ValueError('Danh mục JSON phải là array hồ sơ')
        return [validate(p) for p in data]
    if path.suffix.lower() in ('.jar', '.zip'):
        with zipfile.ZipFile(path) as archive:
            text = archive.read('pchanger-extra/models.properties').decode('utf-8')
    else: text = path.read_text(encoding='utf-8-sig')
    groups = {}
    for line in text.splitlines():
        if not line or line[0] in '#!': continue
        pair = re.split(r'(?<!\\)=', line, maxsplit=1)
        if len(pair) != 2: continue
        match = re.fullmatch(r'([0-9a-f]{64})\.(.+)', pair[0])
        if match: groups.setdefault(match[1], {})[match[2]] = unescape(pair[1])
    result = []
    for key, facts in groups.items():
        if not all(facts.get(k) for k in ('brand', 'model', 'source')): continue
        ext = {'hardware.bound':'true', 'hardware.brand':facts['brand'], 'hardware.model':facts['model'],
               'install.enabled':'false', 'step.enabled':'false', 'gps.enabled':'false',
               'hardware.product':facts.get('product',facts['model']), 'kernel.enabled':'false', 'display.enabled':'false', 'memory.enabled':'false', 'cpu.enabled':'false'}
        if all(facts.get(k) for k in ('display.width','display.height','display.dpi')):
            for k in ('display.width','display.height','display.dpi'): ext[k] = facts[k]
            ext['display.enabled'] = 'true'
        if facts.get('kernel.release'):
            ext.update({'kernel.enabled':'true','kernel.release':facts['kernel.release'],
                        'kernel.releaseOnly':'true','kernel.uptimeBaseMillis':'0'})
        ram = re.match(r'^(\d+(?:\.\d+)?)\s*GB\b',facts.get('ram',''))
        if ram:
            ext.update({'memory.enabled':'true','memory.totalBytes':str(int(float(ram[1])*1024**3)),
                        'memory.reference':facts['ram']+'; '+facts['source']})
        cpu = ('cpu.coreCount','cpu.identities','cpu.maxFrequenciesKHz','cpu.referenceStatus')
        if all(facts.get(k) for k in cpu):
            for k in cpu: ext[k] = facts[k]
            ext['cpu.enabled'] = 'true'
            for flag in ('cpu.procAvailable','cpu.frequencyAvailable'):
                if facts.get(flag) in ('true','false'):ext[flag]=facts[flag]
        identity = {'model':facts['model']}
        for k in ('gpu.vendor','gpu.renderer','gpu.version'):
            if facts.get(k) and '###' not in facts[k]:
                identity[k] = facts[k]; ext['hardware.'+k]=facts[k]
        profile = {'schema':1, 'name':facts['brand']+' / '+facts['model']+' / '+facts.get('product',''),
                   'source':facts['source']+'; user-imported reference '+key,
                   'extended':ext, 'identity':identity, 'build':{}}
        try: result.append(validate(profile))
        except ValueError: continue
    if not result: raise ValueError('Không có model đủ tham chiếu và hợp lệ')
    # No manufacturer/device/fingerprint inference from product names. Full Build
    # overrides require a reviewed JSON profile carrying those explicit fields.
    return sorted(result, key=lambda p:p['name'])
