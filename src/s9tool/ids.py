"""Transport-layer identity generation and validation for Samsung Galaxy S9 family.

One profile = one fixed set of IDs. Never regenerate IDs for a profile that
has already been applied to a device.
"""
from __future__ import annotations
import base64
import json
import re
import secrets
import uuid


# Samsung OUIs on S9/S9+ Wi-Fi adapters (Murata/Broadcom combo)
SAMSUNG_WIFI_OUIS = (
    "B4:EF:39", "5C:0A:5B", "78:1C:5A", "A0:82:1F",
    "E8:50:8B", "F4:9F:54", "00:21:D1", "CC:07:AB",
)
SAMSUNG_BT_OUIS = (
    "CC:07:AB", "B4:EF:39", "78:1C:5A", "5C:0A:5B",
    "A0:82:1F", "E8:50:8B",
)

# ICCID prefix map: operator.numeric (5-6 digit MCC+MNC) → known issuer prefix.
# Format: 89 (ITU-T IIN) + country + issuer digits.
_ICCID_PREFIX = {
    '45201': '8984001',  # Viettel Vietnam
    '45202': '8984002',  # Mobifone Vietnam
    '45204': '8984004',  # Vinaphone Vietnam
    '45205': '8984005',  # Vietnamobile
    '45258': '8984258',  # Reddi (MNC 58)
}
_ICCID_FALLBACK = '89840'  # generic Vietnam prefix when MNC not in map

# Vietnamese mobile number prefixes for E.164 (without leading 0).
# Source: VNPT/MIC allocation table.
_VN_MOBILE_E164 = (
    '32','33','34','35','36','37','38','39',
    '56','58',
    '70','77','78','79',
    '81','82','83','84','85','86','89',
    '90','91','92','93','94','95','96','97','98','99',
)

_VN_SSIDS = (
    "Viettel Telecom", "VNA-2.4G", "TP-LINK_2.4G", "FPT Telecom",
    "Mobifone-5G", "VNPT-Wi-Fi", "FPT_HN1234", "CMC_Telecom",
    "VietTel-Home", "WIFI-QUANCAFE", "Nha_Hang_ABC", "TP-Link_5G",
    "Nha_Toi_123", "HomeWifi", "FPT_SG", "VNPT_Fiber",
    "MobiWiFi", "Gia_Dinh", "WIFI_KHACH", "NHAXACH_123",
)

# OUIs của router/AP (TP-Link, Asus, Huawei, Tenda, D-Link, Netgear, Xiaomi router).
# KHÔNG dùng OUI Samsung phone ở đây — BSSID là MAC của AP xung quanh, không phải MAC điện thoại.
_VN_BSSID_OUIS = (
    "EC:08:6B",  # TP-Link
    "50:C7:BF",  # TP-Link
    "B0:BE:76",  # TP-Link
    "F4:F2:6D",  # TP-Link
    "A8:5E:45",  # Asus
    "50:46:5D",  # Asus
    "4C:1F:CC",  # Huawei (Viettel/VNPT ISP routers)
    "54:89:98",  # Huawei
    "C8:D7:19",  # Tenda
    "1C:7E:E5",  # D-Link
    "14:91:82",  # D-Link
    "9C:3D:CF",  # Netgear
    "F8:A4:5F",  # Xiaomi router
)

# Chuỗi capabilities thực tế từ Wi-Fi scan trên Android 10.
_VN_CAPABILITIES = (
    "[WPA2-PSK-CCMP][ESS]",
    "[WPA2-PSK-CCMP][WPS][ESS]",
    "[WPA2-PSK-CCMP][RSN-PSK-CCMP][ESS]",
    "[WPA3-SAE-CCMP][RSN-SAE-CCMP][ESS]",
    "[WPA2-PSK-CCMP][RSN-PSK-CCMP][WPS][ESS]",
)


def _luhn_check_digit(num14: str) -> str:
    s = 0
    for i, ch in enumerate(num14):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        s += d
    return str((10 - (s % 10)) % 10)


def luhn_valid(imei: str) -> bool:
    if not re.fullmatch(r'[0-9]{15}', imei):
        return False
    return _luhn_check_digit(imei[:14]) == imei[14]


def gen_imei(tac: str) -> str:
    """15-digit IMEI with Luhn check digit. tac must be exactly 8 digits."""
    if not re.fullmatch(r'[0-9]{8}', tac):
        raise ValueError('TAC phải là 8 chữ số')
    stem = tac + ''.join(str(secrets.randbelow(10)) for _ in range(6))
    return stem + _luhn_check_digit(stem)


def gen_serial_samsung() -> str:
    """Samsung S9 serial: 11 chars starting with R or N, rest uppercase alphanum."""
    head = secrets.choice('RN')
    charset = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
    rest = ''.join(secrets.choice(charset) for _ in range(10))
    return head + rest


def gen_android_id() -> str:
    return ''.join(secrets.choice('0123456789abcdef') for _ in range(16))


def gen_gsf_id() -> str:
    return ''.join(secrets.choice('0123456789abcdef') for _ in range(16))


def gen_gaid() -> str:
    return str(uuid.UUID(bytes=secrets.token_bytes(16), version=4))


def gen_mac(ouis: tuple = SAMSUNG_WIFI_OUIS) -> str:
    oui = secrets.choice(ouis)
    tail = ':'.join(f'{secrets.randbelow(256):02X}' for _ in range(3))
    return f'{oui}:{tail}'


def gen_iccid(mcc_mnc: str = '45201') -> str:
    """20-digit ICCID (ITU-T E.118). Prefix derived from MCC+MNC."""
    prefix = _ICCID_PREFIX.get(mcc_mnc[:5], _ICCID_FALLBACK + mcc_mnc[3:5] if len(mcc_mnc) >= 5 else _ICCID_FALLBACK)
    tail = 20 - len(prefix)
    return prefix + ''.join(str(secrets.randbelow(10)) for _ in range(tail))


def gen_imsi(mcc_mnc: str) -> str:
    """15-digit IMSI = MCC(3) + MNC(2–3) + MSIN(variable)."""
    if not re.fullmatch(r'[0-9]{5,6}', mcc_mnc):
        raise ValueError('mcc_mnc phải là 5–6 chữ số')
    msin_len = 15 - len(mcc_mnc)
    return mcc_mnc + ''.join(str(secrets.randbelow(10)) for _ in range(msin_len))


def gen_phone_vn() -> str:
    """Vietnamese mobile number in E.164 (+84 + 9 digits)."""
    prefix = secrets.choice(_VN_MOBILE_E164)
    tail = ''.join(str(secrets.randbelow(10)) for _ in range(7))
    return '+84' + prefix + tail


def gen_bssid_list(n: int = 6) -> list:
    """n plausible Wi-Fi scan entries. First entry is strongest (home AP).

    BSSIDs are AP MAC addresses (router OUIs), not phone OUIs.
    Each BSSID is unique within the list; capabilities vary to match real scans.
    """
    out = []
    seen_bssids: set = set()
    for i in range(n):
        # Regenerate until we get a BSSID not already in this profile's list.
        for _ in range(32):
            bssid = gen_mac(_VN_BSSID_OUIS)
            if bssid not in seen_bssids:
                seen_bssids.add(bssid)
                break
        level = -50 - i * 8 - secrets.randbelow(6)
        freq = secrets.choice([2412, 2437, 2462, 5180, 5200, 5240])
        caps = secrets.choice(_VN_CAPABILITIES)
        out.append({
            'bssid': bssid,
            'ssid': secrets.choice(_VN_SSIDS),
            'level': level,
            'freq': freq,
            'capabilities': caps,
        })
    return out


def generate(tac: str, mcc_mnc: str = '45201') -> dict:
    """Full ids dict for one profile. tac is the 8-digit TAC; mcc_mnc is the operator (default Viettel VN)."""
    imei1 = gen_imei(tac)
    imei2 = imei1
    while imei2 == imei1:
        imei2 = gen_imei(tac)
    mac_wifi = gen_mac(SAMSUNG_WIFI_OUIS)
    mac_bt = mac_wifi
    while mac_bt == mac_wifi:
        mac_bt = gen_mac(SAMSUNG_BT_OUIS)
    n = 3 + secrets.randbelow(6)  # 3–8 entries per guide
    return {
        'imei1': imei1,
        'imei2': imei2,
        'serial': gen_serial_samsung(),
        'android_id': gen_android_id(),
        'gsf_id': gen_gsf_id(),
        'gaid': gen_gaid(),
        'mac_wifi': mac_wifi,
        'mac_bt': mac_bt,
        'bssid_list': json.dumps(gen_bssid_list(n), ensure_ascii=False),
        'iccid': gen_iccid(mcc_mnc),
        'imsi': gen_imsi(mcc_mnc),
        'phone': gen_phone_vn(),
    }


def compact_scanlist(bssid_list_json: str) -> str:
    """Encode a bssid_list JSON string into the runtime config scalar consumed by
    android.util.HChangerWifi: bssid,level,freq,ssidB64,capsB64 joined by ';'."""
    entries = json.loads(bssid_list_json)
    if not isinstance(entries, list) or not 3 <= len(entries) <= 8:
        raise ValueError('bssid_list phải có 3..8 mục')
    parts = []
    for entry in entries:
        bssid = entry['bssid'].upper()
        if not re.fullmatch(r'[0-9A-F]{2}(?::[0-9A-F]{2}){5}', bssid):
            raise ValueError('BSSID không hợp lệ: ' + entry['bssid'])
        level = int(entry['level'])
        freq = int(entry['freq'])
        if not -120 <= level <= 0 or not 1000 <= freq <= 7200:
            raise ValueError('level/freq ngoài phạm vi')
        ssid_b64 = base64.b64encode(str(entry['ssid']).encode('utf-8')).decode('ascii')
        caps_b64 = base64.b64encode(str(entry['capabilities']).encode('utf-8')).decode('ascii')
        parts.append(f'{bssid},{level},{freq},{ssid_b64},{caps_b64}')
    return ';'.join(parts)


def validate(ids: dict) -> dict:
    if not isinstance(ids, dict):
        raise ValueError('ids phải là object')
    allowed = {'imei1', 'imei2', 'serial', 'android_id', 'gsf_id',
               'gaid', 'mac_wifi', 'mac_bt', 'bssid_list',
               'iccid', 'imsi', 'phone'}
    unknown = set(ids) - allowed
    if unknown:
        raise ValueError('ids có trường chưa hỗ trợ: ' + ', '.join(sorted(unknown)))
    for key, value in ids.items():
        if not isinstance(value, str) or not value or len(value) > 4096 or any(c in value for c in '\r\n\0'):
            raise ValueError(f'ids.{key} không hợp lệ')
    for key in ('imei1', 'imei2'):
        if key in ids and not luhn_valid(ids[key]):
            raise ValueError(f'ids.{key} không qua kiểm tra Luhn (phải là 15 số)')
    if 'imei1' in ids and 'imei2' in ids and ids['imei1'] == ids['imei2']:
        raise ValueError('ids.imei1 và ids.imei2 phải khác nhau')
    if 'serial' in ids and not re.fullmatch(r'[RN][A-Z0-9]{10}', ids['serial']):
        raise ValueError('ids.serial phải là 11 ký tự, bắt đầu bằng R hoặc N')
    for key in ('android_id', 'gsf_id'):
        if key in ids and not re.fullmatch(r'[0-9a-f]{16}', ids[key]):
            raise ValueError(f'ids.{key} phải là 16 ký tự hex thường')
    if 'gaid' in ids:
        try:
            u = uuid.UUID(ids['gaid'])
            if u.version != 4:
                raise ValueError()
        except (ValueError, AttributeError):
            raise ValueError('ids.gaid phải là UUID v4')
    for key in ('mac_wifi', 'mac_bt'):
        if key in ids and not re.fullmatch(r'[0-9A-F]{2}(?::[0-9A-F]{2}){5}', ids[key]):
            raise ValueError(f'ids.{key} phải là MAC uppercase XX:XX:XX:XX:XX:XX')
    if 'mac_wifi' in ids and 'mac_bt' in ids and ids['mac_wifi'] == ids['mac_bt']:
        raise ValueError('ids.mac_wifi và ids.mac_bt phải khác nhau')
    if 'iccid' in ids:
        if not re.fullmatch(r'89[0-9]{16,18}', ids['iccid']):
            raise ValueError('ids.iccid phải là 18–20 chữ số bắt đầu bằng 89 (ITU-T E.118)')
    if 'imsi' in ids:
        if not re.fullmatch(r'[0-9]{15}', ids['imsi']):
            raise ValueError('ids.imsi phải là 15 chữ số (MCC+MNC+MSIN)')
    if 'phone' in ids:
        if not re.fullmatch(r'\+[1-9][0-9]{6,14}', ids['phone']):
            raise ValueError('ids.phone phải là E.164 (ví dụ +84901234567, 8–16 ký tự)')
    if 'bssid_list' in ids:
        try:
            entries = json.loads(ids['bssid_list'])
            if not isinstance(entries, list) or not 3 <= len(entries) <= 8:
                raise ValueError('bssid_list phải có 3..8 mục')
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError('mỗi entry phải là object')
                for field in ('bssid', 'ssid', 'level', 'freq', 'capabilities'):
                    if field not in entry:
                        raise ValueError(f'BSSID entry thiếu trường {field}')
                if not re.fullmatch(r'[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}', entry['bssid']):
                    raise ValueError('BSSID entry có địa chỉ MAC không hợp lệ')
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError('ids.bssid_list không phải JSON hợp lệ') from exc
    return ids
