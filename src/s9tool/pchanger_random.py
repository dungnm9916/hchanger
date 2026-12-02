"""Build metadata generation from the reviewed Pchanger 4.4 j methods.

incremental() reproduces java.util.Random and j.a() for an explicit RNG seed.
The full profile generator does not claim to reproduce the original constructor's
wall-clock/new-Random/SecureRandom stream, and leaves transport/native IDs alone.
"""
from __future__ import annotations
import copy
import time
from datetime import datetime,timezone


class JavaRandom:
    def __init__(self,seed):self.state=(int(seed)^0x5DEECE66D)&((1<<48)-1)
    def bits(self,count):
        self.state=(self.state*0x5DEECE66D+11)&((1<<48)-1)
        return self.state>>(48-count)
    def next_int(self,bound):
        if not 0<bound<2**31:raise ValueError('Java Random bound không hợp lệ')
        if bound&-bound==bound:return (bound*self.bits(31))>>31
        while True:
            bits=self.bits(31);value=bits%bound
            if bits-value+bound-1<2**31:return value
    def next_float(self):return self.bits(24)/float(1<<24)


def incremental(seed):
    rng=JavaRandom(seed)
    prefix=('AP2A','AP31','UP1A','UP2A','BP2A','BP3A')[rng.next_int(6)]
    year=24+rng.next_int(2);month=1+rng.next_int(12);day=1+rng.next_int(28)
    number=100+rng.next_int(18405&15262)
    suffix=chr(65+rng.next_int(3))+str(rng.next_int(3))
    return f'{prefix}.{year:02d}{month:02d}{day:02d}.{number}.{suffix}'


def build_id(rng):
    letters='ABCDEFGHIJKLMNOPQRSTUVWXYZ';value=''
    for count in range(1,5):
        value+=letters[int(rng.next_float()*len(letters))]
        if count==3:value+=str(10+rng.next_int(89))
    return value


def complete_build(profile,seed,clock_ms=None):
    result=copy.deepcopy(profile);build=result.get('build',{})
    if not all(build.get(k) for k in ('brand','manufacturer','model','product','device')):
        raise ValueError('Random Build Pchanger cần hồ sơ Build đầy đủ; không suy từ tên model')
    rng=JavaRandom(seed);inc=incremental(seed);identifier=build_id(rng)
    now=int(time.time()*1000) if clock_ms is None else int(clock_ms)
    date_ms=now-(50+rng.next_int(7091&26076))*86400000
    utc_seconds=(now-(50+rng.next_int(5118&28049))*86400000)//1000
    date=datetime.fromtimestamp(date_ms/1000,timezone.utc)
    # Fixed English names, independent of Windows locale/strftime locale.
    weekdays=('Mon','Tue','Wed','Thu','Fri','Sat','Sun')
    months=('Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec')
    display_date=f'{weekdays[date.weekday()]} {months[date.month-1]} {date.day:02d} {date:%H:%M:%S} UTC {date.year}'
    product=build['product'];build['device']=product
    build['fingerprint']=f"{build['brand']}/{product}/{product}:12/{identifier}/{inc}:user/release-keys"
    values={'.date=':display_date,'.utc=':str(utc_seconds),'.fingerprint=':build['fingerprint'],
        '.id=':identifier,'.tags=':'release-keys','.type=':'user','.incremental=':inc,'.release=':'12',
        '.brand=':build['brand'],'.device=':product,'.manufacturer=':build['manufacturer'],
        '.model=':build['model'],'.name=':product,'.product=':product,'.user=':'user',
        '.flavor=':'aosp_'+product+'-user',
        '.description=':f'{product}-user 12 {identifier} {inc} release-keys',
        '.bootloader=':inc,'.PDA=':inc,'.secure=':'1','.debuggable=':'0','ro.treble.enabled=':'true'}
    config=result.setdefault('pchanger',{});config['randomize_build']=True
    config.setdefault('main',{}).update(values)
    from .pchanger_build import VENDOR
    config.setdefault('vendor',{}).update({key:value for key,value in values.items() if key in VENDOR})
    # Country language/timezone are explicit workflow choices as well as legacy
    # build properties; no change is inferred when country is Current.
    workflow=result.get('workflow',{})
    if workflow.get('locale'):
        config['main'].update({'.locale=':workflow['locale'],'.lang=':workflow['locale']})
    if workflow.get('timezone'):config['main']['pchanger.timezone=']=workflow['timezone']
    return result
