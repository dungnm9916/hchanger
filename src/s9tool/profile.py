from __future__ import annotations
import json
import math
import random
import re
import time
import uuid
from pathlib import Path

BOOLS = {f"{group}.enabled" for group in ("install", "step", "gps", "kernel", "display", "cpu", "memory")}
BOOLS |= {"cpu.procAvailable", "cpu.frequencyAvailable", "install.perPackage", "step.shared", "kernel.releaseOnly", "hardware.bound"}
RANGES = {"display.width": (320, 3840), "display.height": (320, 3840), "display.dpi": (120, 960),
          "memory.totalBytes": (256 * 1024**2, 64 * 1024**3), "kernel.uptimeBaseMillis": (0, 8760*3600000),
          "step.base": (0, 10000000), "step.perSecond": (0, 10), "install.minDays": (0, 3650),
          "install.maxDays": (0, 3650), "install.firstMillis": (0, 4102444800000),
          "install.updateMillis": (0, 4102444800000), "gps.latitude": (-90, 90),
          "gps.longitude": (-180, 180), "gps.altitude": (-12000, 100000), "gps.speed": (0, 1000),
          "gps.bearing": (0, 360), "gps.accuracy": (0, 100000), "gps.verticalAccuracy": (0, 100000),
          "gps.speedAccuracy": (0, 1000), "gps.bearingAccuracy": (0, 360), "cpu.coreCount": (1, 32)}
TEXT_KEYS = {"revision", "createdMillis", "hardware.brand", "hardware.model", "hardware.product", "hardware.gpu.vendor", "hardware.gpu.renderer", "hardware.gpu.version", "hardware.preview",
             "kernel.release", "kernel.version", "kernel.builder", "cpu.referenceStatus", "cpu.source",
             "cpu.sourceSha256", "cpu.identities", "cpu.maxFrequenciesKHz", "memory.reference"}
IDENTITY_KEYS = {"model", "platform", "gpu.vendor", "gpu.renderer", "gpu.version",
                 "operator.numeric", "operator.name", "sensor.samsungMetadata"}
BUILD_KEYS = {"brand", "manufacturer", "model", "product", "device", "board", "hardware", "fingerprint"}


def properties(values):
    def escape(s):
        s = str(s)
        s = s.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        s = s.replace("=", "\\=").replace(":", "\\:")
        return "".join(c if 32 <= ord(c) <= 126 else f"\\u{ord(c):04x}" for c in s)
    return ("\n".join(f"{escape(k)}={escape(v)}" for k, v in sorted(values.items())) + "\n").encode("ascii")


def validate(profile):
    if not isinstance(profile, dict) or type(profile.get("schema")) is not int or profile.get("schema") != 1:
        raise ValueError("Hồ sơ phải có schema=1")
    if set(profile) - {"schema", "name", "seed", "extended", "identity", "build", "source"}:
        raise ValueError("Hồ sơ có nhóm chưa hỗ trợ")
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
            number = float(value)
            if not math.isfinite(number) or not RANGES[key][0] <= number <= RANGES[key][1]:
                raise ValueError(key + " ngoài phạm vi")
            if not key.startswith("gps.") and key != "step.perSecond" and number != int(number):
                raise ValueError(key + " phải là số nguyên")
        elif key not in TEXT_KEYS:
            raise ValueError("Trường chưa xác minh: " + key)
        if not isinstance(value, str) or len(value) > 4096 or any(c in value for c in "\r\n\0"):
            raise ValueError("Giá trị phải là chuỗi đơn dòng: " + key)
    if int(ext.get("install.minDays", "0")) > int(ext.get("install.maxDays", "3650")):
        raise ValueError("Khoảng ngày cài không hợp lệ")
    if int(ext.get("install.firstMillis", "0")) > int(ext.get("install.updateMillis", "4102444800000")):
        raise ValueError("Ngày update phải sau ngày cài")
    required = {"display": ["width", "height", "dpi"], "memory": ["totalBytes", "reference"],
                "kernel": ["release", "uptimeBaseMillis"], "gps": ["latitude", "longitude"],
                "cpu": ["coreCount", "identities", "maxFrequenciesKHz", "referenceStatus"]}
    for group, keys in required.items():
        if ext.get(group + ".enabled") == "true" and any(group + "." + k not in ext for k in keys):
            raise ValueError("Thiếu tham chiếu bắt buộc cho " + group)
    if ext.get("cpu.enabled") == "true":
        cores = int(ext["cpu.coreCount"])
        if len(ext["cpu.identities"].split(",")) != cores or len(ext["cpu.maxFrequenciesKHz"].split(",")) != cores:
            raise ValueError("Tham chiếu CPU không khớp số nhân")
        if not all(re.fullmatch(r"[0-9a-fA-F]+:[0-9a-fA-F]+:[0-9a-fA-F]+:[0-9a-fA-F]+", x)
                   for x in ext["cpu.identities"].split(",")):
            raise ValueError("CPU identities không hợp lệ")
    if profile.get("build") and not all(profile["build"].get(k) for k in ("brand", "manufacturer", "model", "product", "device")):
        raise ValueError("Thay Build phải cung cấp nhóm brand/manufacturer/model/product/device nhất quán")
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
    if ext.get("install.enabled") == "true":
        days = rng.randint(int(ext.get("install.minDays", "1")), int(ext.get("install.maxDays", "30")))
        first = int(time.time()*1000) - days * 86400000
        ext["install.firstMillis"] = str(first)
        ext["install.updateMillis"] = str(first + rng.randrange(days * 86400000 + 1))
    if ext.get("step.enabled") == "true":
        ext["step.base"] = str(rng.randint(0, 20000))
    # Hardware/model and GPS coordinates are never randomized independently.
    return validate(result)
