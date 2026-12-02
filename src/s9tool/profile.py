from __future__ import annotations
import json
import math
import random
import re
import time
import uuid
from pathlib import Path

BOOLS = {f"{group}.enabled" for group in ("install", "step", "gps", "kernel", "display", "cpu", "memory", "battery")}
BOOLS |= {"cpu.procAvailable", "cpu.frequencyAvailable", "install.perPackage", "step.shared", "kernel.releaseOnly", "hardware.bound"}
BOOLS.add('kernel.legacyEnabled')
BOOLS.add('wifi.enabled')
BOOLS |= {'thermal.enabled', 'sensor.enabled', 'camera.enabled'}
RANGES = {"display.width": (320, 3840), "display.height": (320, 3840), "display.dpi": (120, 960),
          "memory.totalBytes": (256 * 1024**2, 64 * 1024**3), "kernel.uptimeBaseMillis": (0, 8760*3600000),
          "step.base": (0, 10000000), "step.perSecond": (0, 10), "install.minDays": (0, 3650),
          "install.maxDays": (0, 3650), "install.firstMillis": (0, 4102444800000),
          "install.updateMillis": (0, 4102444800000), "gps.latitude": (-90, 90),
          "gps.longitude": (-180, 180), "gps.altitude": (-12000, 100000), "gps.speed": (0, 1000),
          "gps.bearing": (0, 359.999999), "gps.accuracy": (0, 100000), "gps.verticalAccuracy": (0, 100000),
          "gps.speedAccuracy": (0, 1000), "gps.bearingAccuracy": (0, 180), "cpu.coreCount": (1, 32),
          "battery.designCapacityMah": (500, 10000), "battery.cycleCount": (0, 5000),
          "battery.temperatureTenths": (150, 550), "battery.voltageMv": (3000, 5000)}
TEXT_KEYS = {"gps.province", "revision", "createdMillis", "hardware.brand", "hardware.model", "hardware.product", "hardware.gpu.vendor", "hardware.gpu.renderer", "hardware.gpu.version", "hardware.preview",
             "kernel.release", "kernel.version", "kernel.builder", "cpu.referenceStatus", "cpu.source",
             "cpu.sourceSha256", "cpu.identities", "cpu.maxFrequenciesKHz", "memory.reference", "wifi.scanList",
             "thermal.zones", "sensor.list", "camera.list"}
IDENTITY_KEYS = {"model", "platform", "gpu.vendor", "gpu.renderer", "gpu.version",
                 "operator.numeric", "operator.name", "operator.mode", "sensor.samsungMetadata", "soc.manufacturer"}
BUILD_KEYS = {"brand", "manufacturer", "model", "product", "device", "board", "hardware", "fingerprint"}
BUILD_KEYS |= {'release','sdk','id','incremental','security_patch'}


def properties(values):
    def escape(s, *, value=False):
        s = str(s)
        s = s.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        s = s.replace("=", "\\=").replace(":", "\\:")
        def unicode_escape(c):
            code = ord(c)
            if code > 0xffff:
                code -= 0x10000
                return f"\\u{0xd800 + (code >> 10):04x}\\u{0xdc00 + (code & 0x3ff):04x}"
            return f"\\u{code:04x}"
        escaped = "".join(c if 32 <= ord(c) <= 126 else unicode_escape(c) for c in s)
        # Escaping the first leading space prevents Properties.load from discarding it
        # and any following literal spaces; internal spacing is left byte-identical.
        return "\\" + escaped if value and escaped.startswith(" ") else escaped
    return ("\n".join(f"{escape(k)}={escape(v, value=True)}" for k, v in sorted(values.items())) + "\n").encode("ascii")



def _require_java_decimal(value, key, bits):
    # Android Integer/Long.parse* use an optional ASCII sign and UTF-16
    # Character.digit: BMP decimal digits work; supplementary pairs do not.
    digits = value[1:] if value.startswith(("+", "-")) else value
    if not digits or any(ord(c) > 0xffff or not c.isdecimal() for c in digits):
        raise ValueError(key + " phải là chuỗi số nguyên Java, không khoảng trắng/dấu chấm/số mũ")
    number = int(value)
    if not -(1 << (bits - 1)) <= number < (1 << (bits - 1)):
        raise ValueError(key + " ngoài phạm vi số nguyên Java")


def _require_java_gps_decimal(value, key):
    # Intersection of existing Python float input and EXP1 Double.parseDouble.
    # Preserve text; Java hex/suffix forms stay outside the PC decimal contract.
    if not re.fullmatch(r'[\x01-\x20]*[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[\x01-\x20]*', value):
        raise ValueError(key + ' cần số thập phân Java, không underscore/chữ số Unicode')


def _require_kernel_field(ext, key, required):
    value = ext.get(key, "")
    # PchangerKernel.field uses String.length(), not code-point count or trim.
    units = sum(2 if ord(c) > 0xffff else 1 for c in value)
    if (required and not value) or units > 256:
        raise ValueError(key + " cần " + ("1–256" if required else "0–256") + " đơn vị UTF-16")


def validate(profile):
    if not isinstance(profile, dict) or type(profile.get("schema")) is not int or profile.get("schema") != 1:
        raise ValueError("Hồ sơ phải có schema=1")
    if set(profile) - {"schema", "name", "seed", "extended", "identity", "build", "source", "pchanger", "workflow", "cleanup", "cookies", "legacy", "model_reference", "reference_evidence", "ids"}:
        raise ValueError("Hồ sơ có nhóm chưa hỗ trợ")
    if 'model_reference' in profile:
        from .catalog import validate_model_reference
        ref=validate_model_reference(profile['model_reference'])
        if ref['model']!=profile.get('build',{}).get('model') or ref['board']!=profile.get('identity',{}).get('platform'):
            raise ValueError('Tham chiếu model/board khác Build')
    from .pchanger_build import validate_compatibility
    if 'reference_evidence' in profile:
        from .quality import validate_reference
        validate_reference(profile['reference_evidence'])
    from .workflow import validate_workflow
    validate_compatibility(profile.get('pchanger', {}))
    validate_workflow(profile.get('workflow', {}))
    from .cleanup import validate_cleanup
    validate_cleanup(profile.get('cleanup',{}))
    from .cookies import validate_cookie_apps
    validate_cookie_apps(profile.get('cookies',[]))
    from .legacy_codec import validate_legacy
    validate_legacy(profile.get('legacy',{}))
    if 'ids' in profile:
        from .ids import validate as validate_ids
        validate_ids(profile['ids'])
    requested_serial=profile.get('pchanger',{}).get('main',{}).get('.serialno2=')
    if requested_serial is not None and requested_serial!=profile.get('legacy',{}).get('values',{}).get('SerialNo'):
        raise ValueError('Đổi serial cần SerialNo legacy và transport binding; chưa ghi lên máy')
    ext = profile.get("extended", {})
    if not isinstance(ext, dict):
        raise ValueError("extended phải là object")
    for group, allowed in (("identity", IDENTITY_KEYS), ("build", BUILD_KEYS)):
        values = profile.get(group, {})
        if not isinstance(values, dict) or set(values) - allowed:
            raise ValueError(f"Trường {group} chưa hỗ trợ")
        for value in values.values():
            if not isinstance(value, str) or not value or len(value) > 512 or any(c in value for c in "\r\n\0"):
                raise ValueError(f"Giá trị {group} không hợp lệ")
    for key, value in ext.items():
        if key in BOOLS:
            if value not in ("true", "false"):
                raise ValueError(key + " phải là chuỗi true/false")
        elif key in RANGES:
            if key.startswith('gps.'):
                _require_java_gps_decimal(value, key)
            number = float(value)
            if not math.isfinite(number) or not RANGES[key][0] <= number <= RANGES[key][1]:
                raise ValueError(key + " ngoài phạm vi")
            if not key.startswith("gps.") and key != "step.perSecond" and number != int(number):
                raise ValueError(key + " phải là số nguyên")
        elif key not in TEXT_KEYS:
            raise ValueError("Trường chưa xác minh: " + key)
        if not isinstance(value, str) or len(value) > 4096 or any(c in value for c in "\r\n\0"):
            raise ValueError("Giá trị phải là chuỗi đơn dòng: " + key)
    identity = profile.get('identity', {})
    if identity.get('operator.mode', 'virtual') not in ('virtual', 'physical'):
        raise ValueError('Chế độ SIM phải là virtual hoặc physical')
    if identity.get('operator.mode') == 'virtual' or identity.get('operator.numeric'):
        try:
            name_units = len(identity.get('operator.name', '').encode('utf-16-le')) // 2
        except UnicodeEncodeError as error:
            raise ValueError('Tên nhà mạng phải là Unicode hợp lệ') from error
        if not re.fullmatch('[0-9]{5,6}', identity.get('operator.numeric','')) or not 1 <= name_units <= 128:
            raise ValueError('Định danh SIM cần mã nhà mạng 5–6 số và tên nhà mạng')
    if int(ext.get("install.minDays", "0")) > int(ext.get("install.maxDays", "3650")):
        raise ValueError("Khoảng ngày cài không hợp lệ")
    if int(ext.get("install.firstMillis", "0")) > int(ext.get("install.updateMillis", "4102444800000")):
        raise ValueError("Ngày update phải sau ngày cài")
    if 'gps.province' in ext:
        from .location import provinces
        if ext['gps.province'] not in {'All',*(r['name'] for r in provinces())}:
            raise ValueError('Tỉnh/thành không thuộc danh mục Pchanger')
    required = {"display": ["width", "height", "dpi"], "memory": ["totalBytes", "reference"],
                "kernel": ["release", "uptimeBaseMillis"], "gps": ["latitude", "longitude"],
                "cpu": ["coreCount", "identities", "maxFrequenciesKHz", "referenceStatus"]}
    for group, keys in required.items():
        if ext.get(group + ".enabled") == "true" and any(group + "." + k not in ext for k in keys):
            raise ValueError("Thiếu tham chiếu bắt buộc cho " + group)
    if ext.get("display.enabled") == "true":
        for key in ("display.width", "display.height", "display.dpi"):
            _require_java_decimal(ext[key], key, 32)
    if ext.get("kernel.enabled") == "true":
        _require_java_decimal(ext["kernel.uptimeBaseMillis"], "kernel.uptimeBaseMillis", 64)
        _require_kernel_field(ext, "kernel.release", True)
        # Exact legacy default: only the literal true selects release-only;
        # otherwise all kernel hooks require version as well as release.
        if ext.get("kernel.releaseOnly") != "true":
            _require_kernel_field(ext, "kernel.version", True)
            _require_kernel_field(ext, "kernel.builder", False)
    if ext.get("cpu.enabled") == "true":
        cores = int(ext["cpu.coreCount"])
        if len(ext["cpu.identities"].split(",")) != cores or len(ext["cpu.maxFrequenciesKHz"].split(",")) != cores:
            raise ValueError("Tham chiếu CPU không khớp số nhân")
        if not all(re.fullmatch(r"[0-9a-fA-F]+:[0-9a-fA-F]+:[0-9]+:[0-9]+", x)
                   for x in ext["cpu.identities"].split(",")):
            raise ValueError("CPU identities: implementer/part dùng hex, variant/revision dùng thập phân")
    if profile.get("build") and not all(profile["build"].get(k) for k in ("brand", "manufacturer", "model", "product", "device")):
        raise ValueError("Thay Build phải cung cấp nhóm brand/manufacturer/model/product/device nhất quán")
    build=profile.get('build',{})
    if 'sdk' in build and build['sdk']!='32':raise ValueError('ROM chỉ hỗ trợ API 32; không giả SDK khác runtime')
    if 'security_patch' in build:
        import datetime
        try:datetime.date.fromisoformat(build['security_patch'])
        except ValueError:raise ValueError('Bản vá bảo mật phải là ngày YYYY-MM-DD hợp lệ')
    return profile


def load(path):
    return validate(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def randomize(profile, seed=None):
    result = json.loads(json.dumps(validate(profile)))
    seed = random.SystemRandom().randrange(2**63) if seed is None else seed
    rng = random.Random(seed)
    result["seed"] = seed
    ext = result.setdefault("extended", {})
    ext["revision"] = str(uuid.uuid4())
    ext["createdMillis"] = str(int(time.time()*1000))
    from .location import prepare
    prepare(result,rng)
    if result.get('pchanger',{}).get('randomize_build') and not result.get('legacy',{}).get('generator'):
        from .pchanger_random import complete_build
        result=complete_build(result,seed)
    if result.get('legacy',{}).get('generator'):
        from .legacy_random import generate_profile
        result=generate_profile(result)
    from .automatic_random import apply
    apply(result.setdefault('extended',{}),rng,int(ext['createdMillis']))
    # Freeze final preview GPS in an existing native channel, including imports.
    # Queue validation remains strict; Random Info is the explicit edit boundary.
    native = result.get('legacy',{}).get('values')
    if native:
        if result['extended'].get('gps.enabled')=='true':
            native.update(lat=result['extended']['gps.latitude'],lon=result['extended']['gps.longitude'])
        else:
            for key in ('lat','lon','realtime'):native.pop(key,None)
    # Model/display/CPU hardware references remain tied to the selected model.
    return validate(result)
