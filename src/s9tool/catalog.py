"""Load factual device catalogs with explicit source provenance."""
from __future__ import annotations
import json
import re
import zipfile
import hashlib
from pathlib import Path
from .profile import validate


def merge_catalog(primary,extra,*,prefer_extra=False):
    def key(p):
        b=p.get('build',{});e=p.get('extended',{})
        return (b.get('brand') or e.get('hardware.brand'),b.get('model') or e.get('hardware.model'),
                b.get('product') or e.get('hardware.product'))
    result=[];indexed={}
    def variant(p):
        return (p.get('model_reference',{}).get('board') or p.get('identity',{}).get('platform'),
                p.get('identity',{}).get('gpu.vendor'),p.get('identity',{}).get('gpu.renderer'))
    for p in [*primary,*extra]:
        group=key(p)
        if not any(group):
            # Keep-identity profiles (no brand/model/product) name no device, so
            # they never duplicate one another; each stays a separate entry.
            result.append(p);continue
        positions=indexed.get(group,[])
        same=[(i,result[i]) for i in positions]
        if not same:
            indexed[group]=[len(result)];result.append(p);continue
        if not p.get('build'):continue
        full=[r for _,r in same if r.get('build')]
        if not full:result[same[0][0]]=p
        elif all(variant(r)!=variant(p) for r in full):positions.append(len(result));result.append(p)
        elif prefer_extra:
            position=next(i for i,r in same if r.get('build') and variant(r)==variant(p))
            result[position]=p
    return result


def load_builtin(root):
    """Reviewed profiles take precedence over the same factual catalog device.

    Hardware-only rows remain searchable references, never fabricated Build
    profiles. Keep distinct products of the same model as separate entries.
    """
    root=Path(root);result=[]
    for path in sorted((root/'profiles').glob('*.json')):
        result.append(validate(json.loads(path.read_text(encoding='utf-8'))))
    facts_path=root/'data/device-facts.json'
    if facts_path.is_file():
        facts=json.loads(facts_path.read_text(encoding='utf-8'));raw=list(facts['models'].values())
        for p in result:
            b=p.get('build',{})
            if not b or p.get('model_reference'):continue
            matches=[r for r in raw if (r.get('brand'),r.get('model'),r.get('product'))==(b['brand'],b['model'],b['product'])]
            if len(matches)!=1 or not matches[0].get('cpu'):continue
            row=matches[0];board=row['cpu']
            if p.get('identity',{}).get('platform',board)!=board:continue
            p.setdefault('identity',{})['platform']=board
            p['model_reference']=validate_model_reference({'model':b['model'],'board':board,'model_name':row.get('name',''),
                'source_sha256':facts['provenance']['resource_sha256']})
            validate(p)
    path=root/'data/device-catalog.json'
    if path.exists():
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema')!=1 or not isinstance(data.get('profiles'),list):
            raise ValueError('Danh mục thiết bị đóng gói không hợp lệ')
        result=merge_catalog(result,[validate(p) for p in data['profiles']])
    for p in result:
        if p.get('build') and p.get('model_reference'):
            config=p.setdefault('pchanger',{})
            for key in ('randomize_build','ensure_ipv6','ensure_rild'):config.setdefault(key,True)
    return result


def validate_model_reference(value):
    if not isinstance(value,dict) or set(value)!={'model','board','model_name','source_sha256'}:
        raise ValueError('Tham chiếu model cần model/board/model_name/source_sha256')
    for key in ('model','board','model_name'):
        text=value[key]
        if not isinstance(text,str) or (key!='model_name' and not text) or len(text)>512 or any(c in text for c in '\r\n\0'):
            raise ValueError('Tham chiếu model không hợp lệ: '+key)
    if not isinstance(value['source_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['source_sha256']):
        raise ValueError('Tham chiếu model cần SHA-256 nguồn')
    if any(len(value[key])>=128 for key in ('model','board')):raise ValueError('Model/board vượt giới hạn native generator')
    return value


def compatible_profile(reference,facts,source_hash):
    """Explicit HChanger mapping, never an assertion about OEM/server Build.

    Existing measured facts are preserved. manufacturer uses the factual brand
    label; device follows j's product mapping. Unsupported S9 CPU counts retain
    the real CPU instead of fabricating eight per-core identities.
    """
    import copy
    p=copy.deepcopy(reference)
    required=('brand','model','product','cpu','gpu.vendor','gpu.renderer')
    if any(not isinstance(facts.get(k),str) or not facts[k] for k in required):raise ValueError('Thiếu thông số nguồn để tạo hồ sơ tương thích')
    p['build']={k:facts[k] for k in ('brand','model','product')}
    p['build'].update(manufacturer=facts['brand'],device=facts['product'])
    p['model_reference']=validate_model_reference({'model':facts['model'],'board':facts['cpu'],
        'model_name':facts.get('name',''),'source_sha256':source_hash})
    p.setdefault('identity',{})['platform']=facts['cpu']
    ext=p.setdefault('extended',{})
    if ext.get('cpu.enabled')=='true' and ext.get('cpu.coreCount')!='8':ext['cpu.enabled']='false'
    p['pchanger']={'randomize_build':True,'ensure_ipv6':True,'ensure_rild':True}
    p['source']+='; HChanger compatibility mapping: manufacturer=brand label, device=product; not original server Build; non-8-core CPU kept physical on S9'
    return validate(p)


def import_original_models(data,source_hash):
    """Read oa's grouped JSONArray (array values may themselves be JSON strings).

    cpu is the original DTO's board string, never a measured CPU topology.
    product -> device follows j's explicit mapping; no fingerprint is invented.
    """
    rows=[]
    for group in data:
        if not isinstance(group,dict) or not group:raise ValueError('Nhóm catalog Pchanger không hợp lệ')
        for name,items in group.items():
            if isinstance(items,str):items=json.loads(items)
            if not isinstance(items,list):raise ValueError('Nhóm model phải là array: '+str(name))
            rows.extend(items)
    result=[];seen=set()
    for row in rows:
        required=('brand','model','manufacturer','product','cpu','gpu_vendor','gpu_model')
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) or not row[k] for k in required):
            raise ValueError('Model Pchanger thiếu trường bắt buộc')
        if any(len(row[k])>512 or any(c in row[k] for c in '\r\n\0') for k in required):
            raise ValueError('Model Pchanger có trường không hợp lệ')
        ref=validate_model_reference({'model':row['model'],'board':row['cpu'],
            'model_name':row.get('model_name',''),'source_sha256':source_hash})
        build={k:row[k] for k in ('brand','model','manufacturer','product')}
        build.update(device=row['product'])
        profile=validate({'schema':1,'name':row['brand']+' / '+row['model'],
            'source':'User supplied Pchanger oa catalog; sha256='+source_hash,
            'build':build,'identity':{'model':row['model'],'platform':row['cpu'],
                'gpu.vendor':row['gpu_vendor'],'gpu.renderer':row['gpu_model']},
            'model_reference':ref,'extended':{'hardware.bound':'true',
                'hardware.brand':row['brand'],'hardware.model':row['model'],'hardware.product':row['product']}})
        signature=json.dumps(profile,sort_keys=True)
        if signature not in seen:result.append(profile);seen.add(signature)
    if not result:raise ValueError('Catalog model Pchanger trống')
    return result


def unescape(value):
    def replace(match):
        token = match[1]
        if token.startswith('u'): return chr(int(token[1:], 16))
        return {'n':'\n','r':'\r','t':'\t','f':'\f'}.get(token, token)
    return re.sub(r'\\(u[0-9a-fA-F]{4}|.)', replace, value)


def import_catalog(path):
    path = Path(path)
    if path.suffix.lower() == '.json':
        if path.stat().st_size>32*1024**2:raise ValueError('Catalog vượt 32 MiB')
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, list): raise ValueError('Danh mục JSON phải là array hồ sơ')
        if data and not any(isinstance(row,dict) and 'schema' in row for row in data):
            return import_original_models(data,hashlib.sha256(path.read_bytes()).hexdigest())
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
        if facts.get('name'):ext['hardware.preview']=facts['name']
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
