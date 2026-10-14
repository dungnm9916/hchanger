"""Build a complete, internally consistent preview without touching a device."""
from __future__ import annotations
import json
import random
from .profile import validate, randomize


def changeable(profile):
    try:
        validate(profile)
        build=profile.get('build',{});ext=profile.get('extended',{})
        if not all(build.get(k) for k in ('brand','manufacturer','model','product','device')):return False
        if ext.get('hardware.bound')=='true' and any(ext.get(k) and ext[k]!=build[v] for k,v in
                [('hardware.model','model'),('hardware.product','product')]):return False
        return ext.get('cpu.enabled')!='true' or ext.get('cpu.coreCount')=='8'
    except (ValueError,TypeError):return False


def choose_profile(base, models, regions, *, model=False, country=False, sim=False, region_code=None, seed=None):
    rng=random.Random(seed) if seed is not None else random.SystemRandom()
    result=json.loads(json.dumps(base))
    if model:
        options=[p for p in models if changeable(p)]
        if not options:raise ValueError('Không có model đủ hồ sơ để Random. Chọn All hoặc import hồ sơ đầy đủ.')
        chosen=json.loads(json.dumps(rng.choice(options)))
        for key,value in result.get('extended',{}).items():
            if key.startswith('gps.'):chosen.setdefault('extended',{})[key]=value
        for key in ('operator.name','operator.numeric'):
            if key in result.get('identity',{}):chosen.setdefault('identity',{})[key]=result['identity'][key]
        result=chosen
    region=next((r for r in regions if r['code']==region_code),None)
    if country:
        region=rng.choice(regions)
        result.setdefault('extended',{}).update({'gps.enabled':'true','gps.latitude':region['latitude'],'gps.longitude':region['longitude']})
        identity=result.setdefault('identity',{})
        if not any(c['numeric']==identity.get('operator.numeric') for c in region['carriers']):
            for key in ('operator.name','operator.numeric'):identity.pop(key,None)
    if sim:
        carriers=region['carriers'] if region else [c for r in regions for c in r['carriers']]
        if not carriers:raise ValueError('Quốc gia chưa có preset nhà mạng')
        carrier=rng.choice(carriers)
        result.setdefault('identity',{}).update({'operator.name':carrier['name'],'operator.numeric':carrier['numeric']})
    return randomize(validate(result),rng.randrange(2**63))
