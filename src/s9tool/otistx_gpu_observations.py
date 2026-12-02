"""Bounded GPU-envelope review; API results remain observations, never acceptance."""
from copy import deepcopy
import hashlib

from .otistx_native_observations import MAX_NATIVE_BYTES, STATUSES
from .otistx_protocol import decode


def review_gpu(sample: dict, index: int, *, gles1: bool = False) -> dict:
    result = dict(context={}, rows=[], issues=[])
    context, rows, issues = result.values()
    prefix = f"sample[{index}]: gpu "
    lifecycle_key = "javaEs1GpuLifecycle" if gles1 else "javaGpuLifecycle"
    collector_key = "gpuEs1Collector" if gles1 else "gpuCollector"
    component_key = "egl_gles1" if gles1 else "egl_gles"
    mirror_key = "gpuEs1Observations" if gles1 else "gpuObservations"
    if isinstance(sample.get(lifecycle_key), dict):
        context["java_gpu_lifecycle"] = deepcopy(sample[lifecycle_key])
    metadata = sample.get(collector_key)
    if not isinstance(metadata, dict):
        context.update(status="UNKNOWN", runtime_evidence="NOT_PROVIDED")
        return result  # Legacy samples did not offer this optional collector.
    for key in ("status", "bundled", "bundled_abi", "bundled_sha256", "library_loaded", "jni_invoked", "invocation_attempted", "error"):
        if key in metadata:
            context[key] = deepcopy(metadata[key])
    context["runtime_evidence"] = "COLLECTOR_REPORTED_NOT_INDEPENDENTLY_VERIFIED"
    if metadata.get("status") != "INVOKED" or any(metadata.get(k) is not True for k in ("bundled", "library_loaded", "jni_invoked")):
        issues.append(prefix + "collector unavailable or invocation flags incomplete")
        return result
    try:
        raw = metadata.get("raw_json")
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_NATIVE_BYTES:
            raise ValueError("missing or oversized JSON")
        envelope = decode(raw)
        if type(envelope.get("schema")) is not int or envelope["schema"] != 1 or envelope.get("source") != "NATIVE_GPU" or envelope.get("jni_invoked") is not True:
            raise ValueError("invalid source/schema/invocation marker")
    except (ValueError, UnicodeError) as error:
        issues.append(prefix + str(error))
        return result
    context["raw_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    for key in ("collector_version", "generation", "generation_status", "scope", "not_implemented", "error_code"):
        if key in envelope:
            context[key] = deepcopy(envelope[key])
    issues.append(prefix + "readings not compared with a profile; device acceptance NOT_RUN")
    if type(envelope.get("generation")) is not int or envelope.get("generation_status") == "UNKNOWN":
        issues.append(prefix + "generation unknown")

    def append(key, entry, source):
        if not isinstance(entry, dict):
            issues.append(prefix + "missing or invalid " + key)
            return
        status = entry.get("status")
        valid = isinstance(status, str) and status in STATUSES
        row = dict(sample_index=index, key="gpu." + key, source=source, layer="NATIVE_GPU",
                   status=status if valid else "UNKNOWN", verification="NOT_EVALUATED",
                   value=deepcopy(entry))
        if not valid:
            row["reported_status"] = deepcopy(status)
            issues.append(prefix + "invalid status " + key)
        for field in ("api_domain", "api_error_code", "error_code", "operation"):
            if field in entry:
                row[field] = deepcopy(entry[field])
        rows.append(row)

    egl = envelope.get(component_key)
    append(component_key, egl, "EGL/GLES1 collector" if gles1 else "EGL/GLES collector")
    if isinstance(egl, dict):
        context["egl_lifecycle"] = {k: deepcopy(v) for k, v in egl.items() if k != "observations"}
        if egl.get("previous_context_and_surfaces_restored") is False or egl.get("owned_cleanup_complete") is False:
            issues.append(prefix + "EGL state restoration or cleanup incomplete")
        readings = egl.get("observations")
        if isinstance(readings, dict):
            for key, entry in readings.items():
                append("gl." + key, entry, entry.get("source", entry.get("operation", "GL")) if isinstance(entry, dict) else "GL")
    vulkan = envelope.get("vulkan")
    if not gles1:
        append("vulkan", vulkan, "Vulkan collector")
    if isinstance(vulkan, dict):
        devices = vulkan.get("devices")
        if isinstance(devices, list):
            if len(devices) > 16:
                issues.append(prefix + "Vulkan device limit exceeded; extra rows omitted")
            for number, entry in enumerate(devices[:16]):
                append("vulkan.device." + str(number), entry, "vkGetPhysicalDeviceProperties")
    if mirror_key in sample:
        mirror = sample[mirror_key]
        expected = {k: envelope[k] for k in ((component_key,) if gles1 else (component_key, "vulkan")) if k in envelope}
        if mirror != expected:
            issues.append(prefix + "parsed mirror differs from raw JSON; raw retained")
    return result
