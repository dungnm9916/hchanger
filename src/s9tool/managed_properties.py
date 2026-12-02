"""Restore omitted overrides to the first observed baseline, never a prior model.

The baseline is an observation, not a claim of factory/OEM provenance.
The manifest is snapshotted and rolled back with the property files.
"""
import json

TARGET='etc/HChangerRuntime/managed-properties.json'


def values(text):
    result={}
    for line in text.splitlines():
        if line.lstrip().startswith('#') or '=' not in line:continue
        key,value=line.split('=',1);result[key.strip()]=value
    return result


def replace(text,updates):
    result=[];seen=set()
    for line in text.splitlines():
        key,sep,_=line.partition('=');key=key.strip()
        if sep and key in updates:
            if key not in seen and updates[key] is not None:result.append(key+'='+updates[key])
            seen.add(key)
        else:result.append(line)
    result.extend(key+'='+value for key,value in updates.items() if key not in seen and value is not None)
    return '\n'.join(result)+'\n'


def load(raw):
    if raw is None:return {'schema':1,'baseline_origin':'first-observed-not-factory-certified','files':{}}
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('schema')!=1 or not isinstance(data.get('files'),dict):
        raise ValueError('Manifest quản lý property không hợp lệ; chưa ghi')
    allowed={'build.prop','system_ext/etc/build.prop','vendor/build.prop','vendor/odm/etc/build.prop','vendor/vendor_dlkm/etc/build.prop'}
    if set(data['files'])-allowed:raise ValueError('Manifest quản lý property ngoài target')
    for entry in data['files'].values():
        if not isinstance(entry,dict) or set(entry)!={'baseline','applied'}:raise ValueError('Thiếu baseline/applied')
        for mapping in entry.values():
            if not isinstance(mapping,dict):raise ValueError('Property manifest phải là object')
            for key,value in mapping.items():
                if not isinstance(key,str) or not key or any(c in key for c in '=\n\r\0') or (value is not None and
                    (not isinstance(value,str) or any(c in value for c in '\n\r\0'))):raise ValueError('Property manifest không hợp lệ')
    return data


def prepare(text,entry,reset):
    if not entry or not reset:return text
    current=values(text)
    # External edits must not be mistaken for our own generated value.
    for key,value in entry['applied'].items():
        if current.get(key)!=value:raise ValueError('Property đã bị sửa ngoài giao dịch: '+key+'; chưa ghi')
    return replace(text,{key:entry['baseline'].get(key) for key in entry['applied']})


def record(manifest,name,original,prepared,final,reset):
    before=values(original);base=values(prepared);after=values(final)
    old=manifest['files'].get(name,{'baseline':{},'applied':{}})
    baseline=dict(old['baseline']);applied={} if reset else dict(old['applied'])
    for key in set(base)|set(after):
        if base.get(key)!=after.get(key):
            baseline.setdefault(key,before.get(key))
            applied[key]=after.get(key)
    manifest['files'][name]={'baseline':baseline,'applied':applied}


def encode(manifest):return (json.dumps(manifest,sort_keys=True,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
