"""Offline import of Pchanger's country JSON and oa carrier export.

The caller supplies the decrypted carrier export. No private endpoint is called.
Saved region references contain every input needed for a frozen native preview.
"""
from __future__ import annotations
import copy
import json
import math
import re
from pathlib import Path


def validate_region(region):
    required={'code','name','latitude','longitude','carriers'}
    allowed=required|{'locale','timezones','capital','source_sha256'}
    if not isinstance(region,dict) or required-set(region) or set(region)-allowed:
        raise ValueError('Country reference sai schema')
    if not isinstance(region['code'],str) or not re.fullmatch('[A-Z]{2}',region['code']):raise ValueError('Country code không hợp lệ')
    for key in ('name','capital'):
        value=region.get(key,'')
        if not isinstance(value,str) or len(value)>512 or any(c in value for c in '\r\n\0'):raise ValueError('Tên country không hợp lệ')
    for key,limit in (('latitude',90),('longitude',180)):
        value=region[key]
        if not isinstance(value,str) or len(value)>32 or not math.isfinite(float(value)) or abs(float(value))>limit:raise ValueError('Tọa độ country không hợp lệ')
    if 'locale' in region and (not isinstance(region['locale'],str) or not re.fullmatch('[a-z]{2,3}-[A-Z]{2}',region['locale'])):raise ValueError('Locale country không hợp lệ')
    zones=region.get('timezones',[])
    if not isinstance(zones,list) or len(zones)>100 or any(not isinstance(z,str) or not re.fullmatch(r'[A-Za-z_]+(?:/[A-Za-z0-9_+.-]+)+',z) for z in zones):raise ValueError('Timezone country không hợp lệ')
    if ('locale' in region)!=bool(zones):raise ValueError('Country reference cần cả locale và timezones')
    if not isinstance(region['carriers'],list) or len(region['carriers'])>10000:raise ValueError('Carriers phải là danh sách')
    for carrier in region['carriers']:
        if not isinstance(carrier,dict) or not {'name','numeric'}<=set(carrier) or set(carrier)-{'name','numeric','phone'}:raise ValueError('Carrier sai schema')
        if not isinstance(carrier['name'],str) or not carrier['name'] or len(carrier['name'])>256 or any(c in carrier['name'] for c in '\r\n\0'):raise ValueError('Carrier name không hợp lệ')
        if not isinstance(carrier['numeric'],str) or not re.fullmatch('[0-9]{5,6}',carrier['numeric']):raise ValueError('Carrier MCC/MNC không hợp lệ')
        if 'phone' in carrier and (not isinstance(carrier['phone'],str) or not re.fullmatch('[0-9]{1,4}',carrier['phone'])):raise ValueError('Mã gọi country không hợp lệ')
    if 'source_sha256' in region and (not isinstance(region['source_sha256'],dict) or any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in region['source_sha256'].values())):
        raise ValueError('Country source hash không hợp lệ')
    return region


def import_regions(country_path,carrier_path):
    from .legacy_codec import bridge_directory
    from .storage import sha256
    paths=[Path(country_path),Path(carrier_path)]
    if any(p.stat().st_size>32*1024**2 for p in paths):raise ValueError('Country/carrier export vượt 32 MiB')
    countries,carriers=[json.loads(p.read_text(encoding='utf-8-sig')) for p in paths]
    if not isinstance(countries,list) or not isinstance(carriers,list):raise ValueError('Country và carrier export phải là array')
    languages=json.loads((bridge_directory()/'country-languages.json').read_text(encoding='utf-8'))['languages']
    indexed={};sources={'countries':sha256(paths[0]),'carriers':sha256(paths[1])}
    for row in carriers:
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) for k in ('name','carrier','phone')):raise ValueError('Carrier export cần name/carrier/phone dạng chuỗi')
        code=row['name'].strip().upper()
        if not re.fullmatch('[A-Z]{2}',code):raise ValueError('Carrier name phải là country code')
        for value in row['carrier'].split(','):
            match=re.fullmatch(r'([^-]+)-([0-9]{5,6})',value.strip())
            if not match:raise ValueError('Carrier phải có dạng tên-MCCMNC')
            entry={'name':match[1],'numeric':match[2],'phone':row['phone'].removeprefix('+')}
            if entry not in indexed.setdefault(code,[]):indexed[code].append(entry)
    result=[];seen=set()
    for row in countries:
        if not isinstance(row,dict) or any(k not in row for k in ('country_code','latlng','name','timezones')):raise ValueError('Country JSON thiếu trường')
        code=row['country_code']
        if code in seen:raise ValueError('Country code trùng')
        seen.add(code)
        if not isinstance(row['latlng'],list) or len(row['latlng'])!=2:raise ValueError('Country latlng cần 2 tọa độ')
        region={'code':code,'name':row['name'],'capital':row.get('capital') or '',
            'latitude':str(row['latlng'][0]),'longitude':str(row['latlng'][1]),
            'locale':languages.get(code,'en')+'-'+str(code),'timezones':row['timezones'],
            'carriers':indexed.pop(code,[]),'source_sha256':sources}
        result.append(validate_region(region))
    if indexed:raise ValueError('Carrier có country code không nằm trong country JSON')
    if not result:raise ValueError('Country JSON trống')
    return result


def apply_region(profile,region,rng=None):
    validate_region(region)
    from .workflow import country_workflow
    country_workflow(profile,region['code'])
    if region.get('timezones'):
        zone=rng.choice(region['timezones']) if rng else region['timezones'][0]
        profile.setdefault('workflow',{}).update(locale=region['locale'],timezone=zone)
        if profile.get('pchanger',{}).get('main') is not None:
            profile['pchanger']['main'].update({'.locale=':region['locale'],'.lang=':region['locale'],
                                               'pchanger.timezone=':zone})
    gen=profile.get('legacy',{}).get('generator')
    if gen:
        gen['country']=region['code']
        profile['legacy']['region']=copy.deepcopy(region)
        profile['legacy']['location_mode']='country'
    profile.setdefault('extended',{}).update({'gps.enabled':'true',
        'gps.latitude':region['latitude'],'gps.longitude':region['longitude']})
    identity=profile.setdefault('identity',{})
    if not any(c['numeric']==identity.get('operator.numeric') and c['name']==identity.get('operator.name') for c in region['carriers']):
        for key in ('operator.name','operator.numeric'):identity.pop(key,None)
    return profile
