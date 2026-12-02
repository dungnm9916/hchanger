"""Local Pchanger province presets and Maps coordinate parsing; no HTTP requests."""
import json,math,re,sys,unicodedata
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote


@lru_cache(maxsize=1)
def reference():
    root=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
    data=json.loads((root/'data/locations.json').read_text(encoding='utf-8'))
    if data.get('schema')!=1 or len(data.get('provinces',[]))!=63:raise ValueError('Danh mục Location không đầy đủ')
    return data


def sort_key(name):
    return ''.join(c for c in unicodedata.normalize('NFD',name.replace('Đ','D').replace('đ','d')) if not unicodedata.combining(c)).casefold()


def provinces():return sorted(reference()['provinces'],key=lambda row:sort_key(row['name']))


def coordinates(latitude,longitude):
    try:a,b=float(latitude),float(longitude)
    except (TypeError,ValueError):raise ValueError('Tọa độ cần là số') from None
    if not math.isfinite(a) or not math.isfinite(b) or not -90<=a<=90 or not -180<=b<=180:
        raise ValueError('Vĩ độ từ -90 đến 90; kinh độ từ -180 đến 180')
    return str(a),str(b)


def parse_maps(value):
    if not isinstance(value,str) or len(value)>8192:raise ValueError('Liên kết Maps quá dài hoặc không hợp lệ')
    value=unquote(value.strip())
    for pattern in reference()['maps_patterns']:
        for found in re.finditer(pattern,value):
            try:return coordinates(found[1],found[2])
            except ValueError:continue
    raise ValueError('Chưa tìm thấy tọa độ hợp lệ. Dùng liên kết Maps đầy đủ có @lat,lon, q=, ll= hoặc query=. Liên kết rút gọn cần mở rộng trước.')


def selection(name,rng):
    rows=provinces()
    if name=='All':return rng.choice(rows)
    row=next((r for r in rows if r['name']==name),None)
    if row is None:raise ValueError('Tỉnh/thành không thuộc danh mục Pchanger')
    return row


def prepare(profile,rng):
    ext=profile.get('extended',{});name=ext.get('gps.province')
    if not name or ext.get('gps.enabled')!='true':return
    row=selection(name,rng)
    ext.update({'gps.latitude':row['latitude'],'gps.longitude':row['longitude']})
    if profile.get('legacy',{}).get('generator'):profile['legacy']['location_mode']='profile'
