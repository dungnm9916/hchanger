"""Read native collector envelopes; collector claims are not device acceptance."""
from copy import deepcopy
import hashlib
import re

from .otistx_protocol import ProtocolError, decode

MAX_NATIVE_BYTES = 132096
STATUSES = {"OBSERVED", "PARTIAL", "UNKNOWN", "UNAVAILABLE", "PERMISSION_DENIED"}


def review_native(sample: dict, index: int) -> dict:
    result = {"context": {}, "rows": [], "issues": []}
    context, rows, issues = result["context"], result["rows"], result["issues"]
    prefix = f"sample[{index}]: native "
    metadata = sample.get("nativeCollector")
    if not isinstance(metadata, dict):
        context.update(status="UNKNOWN", runtime_evidence="NOT_PROVIDED")
        issues.append(prefix + "collector metadata missing")
        return result
    for field in ("status", "bundled", "bundled_abi", "bundled_sha256", "library_loaded", "jni_invoked", "error"):
        if field in metadata:
            context[field] = deepcopy(metadata[field])
    context["runtime_evidence"] = "COLLECTOR_REPORTED_NOT_INDEPENDENTLY_VERIFIED"
    if metadata.get("status") != "INVOKED":
        issues.append(prefix + "collector " + str(metadata.get("status", "UNKNOWN")))
        return result
    if any(metadata.get(field) is not True for field in ("bundled", "library_loaded", "jni_invoked")):
        issues.append(prefix + "invocation flags incomplete or contradictory")
        return result
    raw = metadata.get("raw_json")
    try:
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_NATIVE_BYTES:
            raise ProtocolError("missing or oversized native JSON")
        envelope = decode(raw)
        context["raw_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        if "error_code" in envelope:
            context["native_error_code"] = deepcopy(envelope["error_code"])
        if envelope.get("source") != "NATIVE_APP" or envelope.get("jni_invoked") is not True:
            raise ProtocolError("native source/invocation marker missing")
        if type(envelope.get("schema")) is not int or envelope["schema"] != 1:
            raise ProtocolError("unsupported native schema")
        readings = envelope.get("observations")
        if not isinstance(readings, dict):
            raise ProtocolError("native observations missing; invocation is not measurement success")
    except (ValueError, UnicodeError) as error:
        issues.append(prefix + str(error))
        return result
    for field in ("collector_version", "generation", "generation_status", "output_truncated", "omitted_observations", "not_implemented"):
        if field in envelope:
            context[field] = deepcopy(envelope[field])
    if envelope.get("generation") is None or envelope.get("generation_status") == "UNKNOWN":
        issues.append(prefix + "generation unknown")
    if envelope.get("output_truncated") is True:
        issues.append(prefix + "output truncated; observations omitted")
    if not readings:
        issues.append(prefix + "no native readings")
    if "nativeObservations" in sample and sample["nativeObservations"] != readings:
        issues.append(prefix + "parsed mirror differs from raw JSON; raw values retained")
    properties=readings.get('system_properties',{})
    context['profile_properties_complete']=bool(isinstance(properties,dict) and
        properties.get('source')=='__system_property_foreach/read_callback' and properties.get('layer')=='NATIVE_APP' and
        properties.get('profile_properties_complete') is True and type(properties.get('return_code')) is int and properties.get('return_code')==0 and
        type(properties.get('errno')) is int and properties.get('errno')==0 and
        properties.get('order_policy')=='PROFILE_KEYS_FIRST_TWO_PASSES')

    def append(key, entry):
        if not isinstance(entry, dict):
            issues.append(prefix + "invalid reading " + key)
            return
        row = {"sample_index": index, "key": "native." + key, "source": entry.get("source"),
               "layer": entry.get("layer"), "status": entry.get("status"), "verification": "NOT_EVALUATED"}
        for field in ("value", "errno", "error_code", "error", "hex_prefix", "truncated", "return_code"):
            if field in entry:
                row[field] = deepcopy(entry[field])
        if isinstance(entry.get("entries"), list):
            row["value"] = {"entries": len(entry["entries"]), "enumerated": entry.get("enumerated"),
                            "limit": entry.get("limit"), "truncated": entry.get("truncated")}
            if key == "native_network":
                row["value"]["interfaces"] = [{field: item[field] for field in
                    ("name", "flags", "up", "loopback", "running", "flags_changed_during_collection") if field in item}
                    for item in entry["entries"] if isinstance(item, dict)]
        valid = isinstance(row["status"], str) and row["status"] in STATUSES
        valid &= isinstance(row["source"], str) and bool(row["source"].strip()) and row["layer"] == "NATIVE_APP"
        if row["status"] == "OBSERVED" and row.get("value") is None:
            valid = False
        if not valid:
            row.update(status="UNKNOWN", reported_status=entry.get("status"))
            issues.append(prefix + "incomplete or invalid reading " + key)
        rows.append(row)

    for key, entry in readings.items():
        append(key, entry)
        if key == "system_properties" and isinstance(entry, dict) and isinstance(entry.get("entries"), list):
            seen = set()
            for prop in entry["entries"]:
                name = prop.get("name") if isinstance(prop, dict) else None
                if not isinstance(name, str) or not name or name in seen:
                    issues.append(prefix + "invalid or duplicate property name")
                    continue
                seen.add(name)
                append("property." + name, prop.get("reading"))
        if key == "native_cpu" and isinstance(entry, dict) and isinstance(entry.get("entries"), list):
            seen = set()
            for cpu in entry["entries"]:
                name = cpu.get("cpu") if isinstance(cpu, dict) else None
                if not isinstance(name, str) or len(name) > 128 or not re.fullmatch(r"cpu[0-9]+", name) or name in seen:
                    issues.append(prefix + "invalid or duplicate CPU name")
                    continue
                seen.add(name)
                append("cpu." + name + ".online", cpu.get("online"))
                frequencies = cpu.get("frequencies")
                if not isinstance(frequencies, dict):
                    issues.append(prefix + "CPU frequencies missing: " + name)
                    continue
                for field, reading in frequencies.items():
                    append("cpu." + name + "." + field, reading)
        if key == "native_network" and isinstance(entry, dict) and isinstance(entry.get("entries"), list):
            seen = set()
            for interface in entry["entries"]:
                name = interface.get("name") if isinstance(interface, dict) else None
                if not isinstance(name, str) or not name or len(name) > 128 or name in seen:
                    issues.append(prefix + "invalid or duplicate interface name")
                    continue
                seen.add(name)
                append("network." + name + ".hardware_address", interface.get("hardware_address"))
                addresses = interface.get("addresses")
                if not isinstance(addresses, list):
                    issues.append(prefix + "interface addresses missing: " + name)
                    continue
                for number, address in enumerate(addresses):
                    if not isinstance(address, dict):
                        issues.append(prefix + "invalid address: " + name)
                        continue
                    append("network." + name + ".address." + str(number), address.get("reading"))
                    if rows and rows[-1]["key"] == "native.network." + name + ".address." + str(number):
                        rows[-1].update(address_family=address.get("family"), scope_id=address.get("scope_id"))
    return result
