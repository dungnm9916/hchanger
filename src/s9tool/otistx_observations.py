"""Summarize collector provenance without promoting observations to verification."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from .otistx_native_observations import review_native
from .otistx_gpu_observations import review_gpu

STATUSES = frozenset({"OBSERVED", "UNKNOWN", "UNAVAILABLE", "PERMISSION_DENIED", "PARTIAL"})


def _gpu_source_comparison(sample, gpu, index):
    """Compare literal renderer strings within one sample, never profile truth."""
    values = []

    def observed(entry, field, source, layer, truncated='truncated'):
        return (isinstance(entry, dict) and entry.get('status') == 'OBSERVED'
                and entry.get('source') == source and entry.get('layer', layer) == layer
                and entry.get(truncated, False) is False
                and isinstance(entry.get(field), str) and bool(entry[field]))

    observations = sample.get('observations')
    java = observations.get('gpuRenderer') if isinstance(observations, dict) else None
    if observed(java, 'value', 'android.opengl.GLES20.glGetString', 'JAVA') and java.get('layer') == 'JAVA':
        values.append(dict(source=java['source'], layer='JAVA', key='gpuRenderer', value=java['value']))
    vulkan_ok = any(row['key'] == 'gpu.vulkan' and row['status'] == 'OBSERVED'
                    and row['value'].get('truncated', False) is False for row in gpu['rows'])
    for row in gpu['rows']:
        entry = row.get('value')
        if row['key'] == 'gpu.gl.renderer' and isinstance(entry, dict) and entry.get('truncated') is False and observed(
                entry, 'value', 'glGetString.GL_RENDERER', 'NATIVE_GPU'):
            values.append(dict(source='glGetString.GL_RENDERER', layer='NATIVE_GPU', key=row['key'], value=entry['value']))
        elif row['key'].startswith('gpu.vulkan.device.') and vulkan_ok and isinstance(entry, dict) and entry.get('name_truncated') is False and observed(
                entry, 'name', 'vkGetPhysicalDeviceProperties', 'NATIVE_GPU', 'name_truncated'):
            values.append(dict(source='vkGetPhysicalDeviceProperties', layer='NATIVE_GPU',
                               key=row['key'], value=entry['name']))
    provenance = sample.get('provenance')
    return dict(sample_index=index, run_id=provenance.get('run_id') if isinstance(provenance, dict) else None,
                status='INSUFFICIENT_OBSERVATIONS' if len({(row['source'], row['layer']) for row in values}) < 2 else
                    'IDENTICAL_OBSERVED_STRINGS' if len({row['value'] for row in values}) == 1 else 'SOURCE_VALUES_DIFFER',
                verification='NOT_EVALUATED', scope='SAME_SAMPLE_LITERAL_RENDERER_STRINGS_ONLY', sources=values)


def summarize(samples: list, *, expected_generation: int | None = None) -> dict:
    if expected_generation is not None and (type(expected_generation) is not int or expected_generation < 0):
        raise ValueError("expected_generation must be a nonnegative integer")
    rows, contexts, issues, generations, boots, native_contexts, gpu_contexts = [], [], [], [], [], [], []
    gpu_source_comparisons = []
    for index, sample in enumerate(samples):
        prefix = f"sample[{index}]"
        if not isinstance(sample, dict):
            issues.append(prefix + ": invalid sample")
            contexts.append({})
            native_contexts.append({})
            gpu_contexts.append({})
            gpu_source_comparisons.append(dict(sample_index=index, run_id=None,
                status='INSUFFICIENT_OBSERVATIONS', verification='NOT_EVALUATED',
                scope='SAME_SAMPLE_LITERAL_RENDERER_STRINGS_ONLY', sources=[]))
            continue
        native = review_native(sample, index)
        native_contexts.append(native['context'])
        rows.extend(native['rows'])
        issues.extend(native['issues'])
        gpu = review_gpu(sample, index)
        gpu_source_comparisons.append(_gpu_source_comparison(sample, gpu, index))
        gpu_contexts.append(gpu['context'])
        rows.extend(gpu['rows'])
        issues.extend(gpu['issues'])
        provenance = sample.get("provenance")
        if not isinstance(provenance, dict):
            issues.append(prefix + ": collector provenance missing (legacy or incomplete sample)")
            provenance = {}
        contexts.append(deepcopy(provenance))
        for key in ("collector_version", "run_id", "package", "boot_id"):
            if not isinstance(provenance.get(key), str) or not provenance[key].strip():
                issues.append(prefix + ": missing " + key)
        for key in ("uid", "pid", "started_elapsed_ms", "finished_elapsed_ms"):
            if type(provenance.get(key)) is not int or provenance[key] < 0:
                issues.append(prefix + ": invalid " + key)
        started, finished = provenance.get("started_elapsed_ms"), provenance.get("finished_elapsed_ms")
        if type(started) is int and type(finished) is int and finished < started:
            issues.append(prefix + ": elapsed clock moved backwards")
        generation = provenance.get("generation")
        if type(generation) is not int or generation < 0 or provenance.get("generation_status") == "UNKNOWN":
            issues.append(prefix + ": generation unknown")
        else:
            generations.append(generation)
            if expected_generation is not None and generation != expected_generation:
                issues.append(prefix + ": generation differs from requested generation")
        boot = provenance.get("boot_id")
        if isinstance(boot, str) and boot:
            boots.append(boot)
        observations = sample.get("observations")
        if not isinstance(observations, dict):
            issues.append(prefix + ": observations missing")
            continue
        if not observations:
            issues.append(prefix + ": no observations")
        for key, entry in observations.items():
            if not isinstance(entry, dict):
                issues.append(prefix + ": invalid observation " + str(key))
                continue
            row = {"sample_index": index, "key": str(key), "source": entry.get("source"),
                   "layer": entry.get("layer"), "status": entry.get("status"),
                   "verification": "NOT_EVALUATED"}
            for field in ("value", "error_class", "error", "elapsed_realtime_ms"):
                if field in entry:
                    row[field] = deepcopy(entry[field])
            invalid = not isinstance(row["status"], str) or row["status"] not in STATUSES
            invalid |= not all(isinstance(row[field], str) and row[field].strip() for field in ("source", "layer"))
            if row["status"] == "OBSERVED" and ("value" not in entry or entry["value"] is None):
                invalid = True
            if invalid:
                row.update(status="UNKNOWN", reported_status=entry.get("status"))
                issues.append(prefix + ": incomplete or invalid observation " + str(key))
            rows.append(row)
    if not samples:
        issues.append("No application samples")
    if len(set(generations)) > 1:
        issues.append("Generation changed between samples")
    if len(set(boots)) > 1:
        issues.append("Boot changed between samples")
    runs = [context.get("run_id") for context in contexts if isinstance(context.get("run_id"), str)]
    if len(runs) != len(set(runs)):
        issues.append("Duplicate run_id: repeated sample cannot establish independent collection")
    return {"schema": 1, "scope": "COLLECTOR_OBSERVATIONS_ONLY", "verification": "NOT_EVALUATED",
            "context_status": "UNVERIFIED" if issues else "CONTEXT_PRESENT",
            "issues": issues, "counts": dict(Counter(row["status"] for row in rows)),
            "contexts": contexts, "native_contexts": native_contexts, "gpu_contexts": gpu_contexts, "rows": rows,
            "gpu_source_comparisons": gpu_source_comparisons}
