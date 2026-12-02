"""Create a frozen profile using the original j data generator, not its UI/controller."""
import copy
import json
import secrets
from .legacy_codec import LegacyCodec,bridge_directory
from .workflow import COUNTRIES

FIELDS={'SerialNo':'P','GLVendor':'B','GLRender':'z','GLVersion':'O','lat':'e','lon':'q',
    'realtime':'R','model':'d','wifiName':'w','BSSID':'j','wifiMac':'a','salt':'r','IMEI':'t',
    'Meid':'x','SimOperator':'Ea','CountryCode':'A','SimSerial':'i','SubscriberId':'Q',
    'IccSerialNumber':'i','PhoneNumber':'La','PhoneNumberMsisdn':'S','SimOperatorName':'n'}
MAIN_FIELDS={'.date=':'ja','.utc=':'anyValidIdentifierName','.fingerprint=':'W','.id=':'K',
    '.tags=':'X','.type=':'k','.incremental=':'Y','.release=':'o','.brand=':'p','.device=':'v',
    '.manufacturer=':'G','.model=':'d','.name=':'v','.user=':'u','.host=':'Z','.locale=':'D',
    '.lang=':'D','pchanger.timezone=':'y','.product=':'v','.description=':'H','.baseband=':'N',
    '.bootloader=':'f','.serialno2=':'P','.PDA=':'Y','.did=':'c','.ap_serial=':'U',
    '.hardware=':'U','.wifimac=':'a','.wifiname=':'w','.bssid=':'j','pchanger.webview=':'l',
    'pchanger.gps=':'C','ro.product.board=':'E','ro.boot.vbmeta.digest=':'F'}
DIAL={'VN':'84','TH':'66','US':'1','GB':'44','JP':'81','KR':'82','SG':'65','DE':'49'}


def luhn_digit(digits):
    total=0
    for index,char in enumerate(reversed(digits)):
        number=int(char)*(2 if index%2==0 else 1)
        total+=number//10+number%10
    return str((-total)%10)


def generate_profile(profile):
    result=copy.deepcopy(profile);legacy=result['legacy'];config=legacy['generator']
    build=result.get('build',{});identity=result.get('identity',{});ext=result.get('extended',{})
    if build.get('model')!=config['model']:raise ValueError('Model mới chưa có TAC/board tham chiếu; không dùng TAC model cũ')
    if not all(build.get(key) for key in ('brand','manufacturer','product','model')):raise ValueError('Thiếu Build cho native generator')
    if not all(identity.get(key) for key in ('gpu.vendor','gpu.renderer','operator.numeric','operator.name')):
        raise ValueError('Chọn GPU và nhà mạng có MCC/MNC trước Random native')
    country=config['country']
    from .regions import validate_region
    region=legacy.get('region')
    if region is None:
        regions=json.loads((bridge_directory().parent/'regions.json').read_text(encoding='utf-8'))['countries']
        region=next((r for r in regions if r['code']==country),None)
    if region is None:raise ValueError('Chưa có dữ liệu country cho native generator')
    validate_region(region)
    if region['code']!=country:raise ValueError('Country reference khác country đã chọn')
    carrier=next((c for c in region['carriers'] if c['numeric']==identity['operator.numeric'] and c['name']==identity['operator.name']),None)
    if carrier is None:raise ValueError('Nhà mạng không thuộc country đã chọn')
    if '-' in identity['operator.name']:raise ValueError('Tên nhà mạng chứa dấu - gây mơ hồ parser Pchanger gốc; cần carrier export đúng định dạng')
    phone=carrier.get('phone',DIAL.get(country))
    if not phone:raise ValueError('Nhà mạng chưa có mã gọi country từ export gốc')
    if config['tac']=='original':imei='ORIGINAL'
    else:
        stem=config['tac']+''.join(str(secrets.randbelow(10)) for _ in range(6));imei=stem+luhn_digit(stem)
    if region.get('timezones'):
        locale=region['locale'];zone=secrets.choice(region['timezones'])
    elif country in COUNTRIES:locale,zone=COUNTRIES[country]
    else:raise ValueError('Chưa có locale/timezones cho native generator')
    result.setdefault('workflow',{}).update(locale=locale,timezone=zone)
    latitude=ext.get('gps.latitude',region['latitude']);longitude=ext.get('gps.longitude',region['longitude'])
    if legacy.get('location_mode')=='country':
        # fa's country selector adds an independent positive offset to each
        # coordinate, then DecimalFormat("#.######"). No fixed seed is claimed.
        rng=secrets.SystemRandom()
        latitude=format(float(region['latitude'])+rng.uniform(0.000001,0.09),'.6f').rstrip('0').rstrip('.')
        longitude=format(float(region['longitude'])+rng.uniform(0.000001,0.09),'.6f').rstrip('0').rstrip('.')
        if abs(float(latitude))>90 or abs(float(longitude))>180:raise ValueError('Random country tạo tọa độ ngoài giới hạn')
        if ext.get('gps.enabled')=='true':ext.update({'gps.latitude':latitude,'gps.longitude':longitude})
    fields=[build['brand'],build['model'],result.get('model_reference',{}).get('model_name',''),build['manufacturer'],build['product'],config['board'],
        identity['gpu.vendor'],identity['gpu.renderer'],imei,country.lower(),
        identity['operator.name']+'-'+identity['operator.numeric'],phone,country,region['name'],region.get('capital',''),zone,latitude,longitude,locale]
    raw=LegacyCodec(**legacy['codec']).generate(fields)
    required=set(FIELDS.values())|set(MAIN_FIELDS.values())|{'M','g','I','ia'}
    if required-set(raw):raise ValueError('Bộ sinh gốc thiếu trường bắt buộc; chưa tạo preview')
    legacy['values']={key:raw[field] for key,field in FIELDS.items()}
    if ext.get('gps.enabled')!='true':
        for key in ('lat','lon','realtime'):legacy['values'].pop(key,None)
    # Exynos S9 family (G960F/G965F/N960F) has no CDMA modem; MEID must be empty.
    _exynos_suffixes=('F','N','FDS','NDS','F/DS','N/DS')
    _model_upper=config.get('model','').upper()
    if any(_model_upper.endswith(s.upper()) for s in _exynos_suffixes) and not any(
            _model_upper.endswith(c) for c in ('G9600','G9650','N9600')):
        legacy['values'].pop('Meid',None)
    legacy.update(reset_utils=True,kernel={'version':raw['M'],'uptime':raw['g'],'uname_r':raw['I'],'uname_v':raw['ia']})
    if ext.get('kernel.legacyEnabled')=='false':legacy.pop('kernel',None)
    build.update(brand=raw['p'],manufacturer=raw['G'],model=raw['d'],product=raw['v'],device=raw['v'],fingerprint=raw['W'])
    identity.update({'model':raw['d'],'gpu.vendor':raw['B'],'gpu.renderer':raw['z'],'gpu.version':raw['O'],
        'operator.numeric':raw['Ea'],'operator.name':raw['n'],'platform':raw['E']})
    from .pchanger_build import VENDOR
    main={key:raw[field] for key,field in MAIN_FIELDS.items()}
    main.update({'.flavor=':'aosp_'+raw['v']+'-user','.secure=':'1','.debuggable=':'0','ro.treble.enabled=':'true'})
    vendor={key:value for key,value in main.items() if key in VENDOR};vendor.update({'.hardware=':raw['E'],'.platform=':raw['E']})
    result['pchanger']={'randomize_build':True,'main':main,'vendor':vendor,'ensure_ipv6':True,'ensure_rild':True}
    # Use the native kernel values as the source, avoiding an older Extended override.
    if legacy['kernel']:ext['kernel.enabled']='false'
    result['build']=build;result['identity']=identity;result['extended']=ext
    # Populate ids block from TAC when not already set by an earlier run.
    tac=config.get('tac')
    if tac and tac!='original' and 'ids' not in result:
        from .ids import generate as generate_ids
        result['ids']=generate_ids(tac)
    # Flatten the scan fingerprint into the runtime projection channel so the ROM
    # consumer (android.util.HChangerWifi) can serve WifiManager.getScanResults.
    if result.get('ids',{}).get('bssid_list') and 'wifi.scanList' not in result['extended']:
        from .ids import compact_scanlist
        result['extended']['wifi.enabled']='true'
        result['extended']['wifi.scanList']=compact_scanlist(result['ids']['bssid_list'])
    return result
