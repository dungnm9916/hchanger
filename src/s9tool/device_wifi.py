"""Pchanger Extended DeviceWifi command and connection semantics."""
import re,time
from .adb import DeviceError,quote

SECURITIES={'open':'Không mật khẩu','wpa2':'WPA/WPA2 Personal','wpa3':'WPA3 Personal',
            'owe':'Enhanced Open (OWE)','wep':'WEP (nếu Android hỗ trợ)'}


def validate(profile):
    if not isinstance(profile,dict) or set(profile)-{'ssid','password','security','hidden','automatic'}:raise ValueError('Cấu hình Wi-Fi không hợp lệ')
    ssid=profile.get('ssid');password=profile.get('password','');security=profile.get('security','wpa2')
    if not isinstance(ssid,str) or not 1<=len(ssid.encode('utf-8'))<=32 or any(c in ssid for c in '\r\n\0'):raise ValueError('Tên Wi-Fi cần 1–32 byte UTF-8, không xuống dòng')
    if security not in SECURITIES or not isinstance(password,str) or any(c in password for c in '\r\n\0'):raise ValueError('Bảo mật hoặc mật khẩu Wi-Fi không hợp lệ')
    if security in ('wpa2','wpa3','wep') and not password:raise ValueError('Cần mật khẩu cho loại mạng đã chọn')
    if security=='wpa2' and not 8<=len(password.encode('utf-16-le'))//2<=63:raise ValueError('Mật khẩu WPA/WPA2 cần 8–63 ký tự')
    if security=='wpa3' and len(password.encode('utf-8'))>63:raise ValueError('Mật khẩu WPA3 tối đa 63 byte UTF-8')
    if len(password)>256:raise ValueError('Mật khẩu Wi-Fi quá dài')
    if any(type(profile.get(k,False)) is not bool for k in ('hidden','automatic')):raise ValueError('Tùy chọn Wi-Fi cần boolean')
    return {'ssid':ssid,'password':password if security in ('wpa2','wpa3','wep') else '',
            'security':security,'hidden':profile.get('hidden',False),'automatic':profile.get('automatic',False)}


def command(profile):
    p=validate(profile)
    return 'cmd wifi connect-network '+quote(p['ssid'])+' '+p['security']+(' '+quote(p['password']) if p['security'] in ('wpa2','wpa3','wep') else '')+(' -h' if p['hidden'] else '')


def connected(output,ssid):
    for line in output.splitlines():
        line=line.strip()
        if line.startswith('Wifi is connected to '):
            value=line[len('Wifi is connected to '):].strip()
            if value in (ssid,'"'+ssid+'"'):return True
        match=re.search(r'\bSSID: (.*?), BSSID:',line)
        if match and 'COMPLETED' in line and match[1] in (ssid,'"'+ssid+'"'):return True
    return False


def connect(adb,serial,profile,*,sleep=time.sleep):
    p=validate(profile)
    stage='android'
    try:
        if adb.prop(serial,'ro.twrp.version') or adb.prop(serial,'sys.boot_completed')!='1':
            raise DeviceError('Wi-Fi chỉ chạy khi Android đã khởi động, không chạy trong recovery')
        stage='capability';help_text=adb.shell(serial,'cmd wifi help',timeout=15)
        syntax=next((line for line in help_text.splitlines() if 'connect-network' in line),'')
        if p['security'] not in syntax or p['hidden'] and '-h - Mark the network hidden' not in help_text:
            raise DeviceError('Android không hỗ trợ kiểu mạng/SSID ẩn đã chọn qua ADB')
        stage='command'
        for cmd in ('cmd wifi set-wifi-enabled enabled',command(p)):
            out=adb.shell(serial,cmd+'; rc=$?; echo HCHANGER_WIFI_EXIT_$rc',timeout=15)
            if 'HCHANGER_WIFI_EXIT_0' not in out.splitlines() or any(s in out for s in ('Exception','Connection failed')):
                raise DeviceError('Android từ chối lệnh kết nối Wi-Fi')
        stage='status'
        for _ in range(15):
            if connected(adb.shell(serial,'cmd wifi status',timeout=15),p['ssid']):return {'status':'connected','security':p['security']}
            sleep(2)
        raise DeviceError('Chưa xác nhận kết nối Wi-Fi sau 30 giây')
    except Exception:
        # ADB errors may echo the secret-bearing command. Never propagate it to logs/queue.
        reasons={'android':'Android chưa sẵn sàng hoặc máy đang ở recovery.','capability':'Chưa xác nhận Android hỗ trợ loại bảo mật hoặc SSID ẩn đã chọn.',
                 'command':'Android chưa chấp nhận lệnh kết nối.','status':'Chưa xác nhận đúng mạng trong thời gian chờ.'}
        raise DeviceError('Kết nối Wi-Fi chưa hoàn tất. '+reasons[stage]+' Kiểm tra cấu hình mạng trên điện thoại. Không có mật khẩu trong Log.') from None
