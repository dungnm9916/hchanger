"""Pchanger 4.4 property matching contract, implemented without shell interpolation.

Matcher order is significant. These are requested file edits, not claims that
the ROM consumes every property or changes physical hardware.
"""
from __future__ import annotations

MAIN = ('.date=', '.utc=', '.fingerprint=', '.id=', '.tags=', '.type=',
        '.incremental=', '.release=', '.brand=', '.device=', '.manufacturer=',
        '.model=', '.name=', '.user=', '.host=', '.flavor=', '.locale=', '.lang=',
        'pchanger.timezone=', '.product=', '.description=', '.baseband=',
        '.bootloader=', '.serialno2=', '.secure=', '.debuggable=', '.PDA=',
        'ro.treble.enabled=', '.did=', '.ap_serial=', '.hardware=', '.wifimac=',
        '.wifiname=', '.bssid=', 'pchanger.webview=', 'pchanger.gps=',
        'ro.product.board=', 'ro.boot.vbmeta.digest=')
VENDOR = ('.date=', '.utc=', '.fingerprint=', '.id=', '.tags=', '.type=',
          '.incremental=', '.release=', '.brand=', '.device=', '.manufacturer=',
          '.model=', '.name=', '.hardware=', '.platform=')
VENDOR_TARGETS = ('vendor/build.prop', 'vendor/odm/etc/build.prop',
                  'vendor/vendor_dlkm/etc/build.prop')


def with_region(profile):
    """Freeze the ROM-facing region alongside Android's post-boot request."""
    import copy
    result=copy.deepcopy(profile)
    workflow=result.get('workflow',{})
    requested={}
    if 'locale' in workflow:requested.update({'.locale=':workflow['locale'],'.lang=':workflow['locale']})
    if 'timezone' in workflow:requested['pchanger.timezone=']=workflow['timezone']
    if requested:
        main=result.setdefault('pchanger',{}).setdefault('main',{})
        for key,value in requested.items():
            if key in main and main[key]!=value:
                raise ValueError('Quốc gia trong ROM và thiết lập sau boot mâu thuẫn: '+key)
            main[key]=value
    return result


def validate_compatibility(config):
    if not isinstance(config, dict) or set(config) - {'main', 'vendor', 'ensure_ipv6', 'ensure_rild','randomize_build'}:
        raise ValueError('pchanger chỉ nhận main/vendor/ensure_ipv6/ensure_rild/randomize_build; native identity chưa hỗ trợ')
    for group, allowed in (('main', MAIN), ('vendor', VENDOR)):
        values = config.get(group, {})
        if not isinstance(values, dict) or set(values) - set(allowed):
            raise ValueError('Matcher Pchanger chưa hỗ trợ: ' + group)
        for key, value in values.items():
            if not isinstance(value, str) or not value or len(value) > 512 or any(c in value for c in '\r\n\0'):
                raise ValueError('Giá trị Pchanger không hợp lệ: ' + key)
    for key in ('ensure_ipv6', 'ensure_rild','randomize_build'):
        if key in config and type(config[key]) is not bool:
            raise ValueError(key + ' phải là boolean')
    return config


def rewrite(text, values, *, vendor=False, primary=False, ensure_ipv6=False, ensure_rild=False):
    """Replicate ordered contains matching, preserving the original property key.

    Like the original, missing keys are not added except the explicitly selected
    primary/vendor additions. '.hardware=' is independently supplied per branch.
    """
    order = VENDOR if vendor else MAIN
    lines = text.splitlines()
    if primary and '.PDA=' in values and not any(line.partition('=')[0].strip()=='ro.build.PDA' for line in lines):
        # EXP1/AOSP omits Samsung's PDA property. Publish an explicitly
        # requested profile value; this does not attest physical firmware.
        lines.append('ro.build.PDA=')
    if primary and '.serialno2=' in values and 'ro.boot.serialno2' not in text:
        lines.append('ro.boot.serialno2=bbbbb')
    if primary and ensure_ipv6 and 'persist.sys.disable_ipv6' not in text:
        lines.append('persist.sys.disable_ipv6=1')
    if vendor and ensure_rild and 'vendor.sec.rild.libpath2=' not in text:
        lines.append('vendor.sec.rild.libpath2=/vendor/lib64/libsec-ril-dsds.so')
    result = []
    for line in lines:
        if 'error' in line:
            continue
        # A phone brand is not a SoC manufacturer. This field has its own
        # explicit reference and must never enter the broad legacy matcher.
        if line.partition('=')[0].strip()=='ro.soc.manufacturer':
            result.append(line)
            continue
        for matcher in order:
            if matcher in line:
                # First matcher wins even if it was not requested in this plan.
                if matcher in values and '=' in line:
                    line = line.split('=', 1)[0] + '=' + values[matcher]
                break
        result.append(line)
    return '\n'.join(result) + '\n'
