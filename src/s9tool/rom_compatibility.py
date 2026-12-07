"""Pinned component contracts; metadata/branding never authorizes ROM writes.

OtisTX hashes were read from the supplied 1.1 ROM, not a remote endpoint.
Recognizing a binary set is not physical-device acceptance of that release.
"""
import re

BASE_HASHES = {
    'apex/com.android.art/javalib/core-oj.jar': '5514590d4a34e66f628eb8f3fa58d026916fb150ff0be1fba260de375dd0a8a9',
    'framework/framework.jar': 'df30e51c7d3142e20c60b024497401a58c928066adaebade3b2c0131b677a91e',
    'framework/services.jar': '50189effb34bdb24200b79e5782967c1b3e9b407c653fb53e66118ec59864328',
    'apex/com.android.wifi/javalib/framework-wifi.jar': 'f6e321e02a85d1d2729de4ab3691c5b1a1481656a7f3d59e97cafbd8772455a3',
    'lib/libandroid_runtime.so': 'da780ca2e88d302c06f03c596a00f4b336f328b20b463691759b270e0e11d503',
    'lib64/libandroid_runtime.so': '15f71d704ed9dcb9b6f5644dacd1445613cabe3b4ca1d85efdd0d33206363ecb',
    'lib/libpchanger_rt.so': 'c2cbffbde45e2db6368e65ee42e3ca0be49447d2280602a2ae543eb2835ee157',
    'lib64/libpchanger_rt.so': '5dee4f01c3810a8279a59cf84d717cc77bb03908fc0a74fd6263253c977b8e1d',
}
OTISTX_SERVICES = '92518a063045940ef1d6ae375e371578617ea602f241a19dd234da35013d721c'
RUNTIME_HASHES = {
    'apex/com.android.art/javalib/core-oj.jar': '098e9c660da1ac37cbab7fc72f5eda324e109061aafff662ada68aa0956a7b1d',
    'framework/framework.jar': '7fc8790cc37945df8f86973319c1f930524030047eabecdcf1d2156978809613',
}


def component_sets():
    """Enumerate complete known contracts, never arbitrary per-file mixing."""
    for name, services in (('extended-exp1', BASE_HASHES['framework/services.jar']),
                           ('otistx-1.1-exp1', OTISTX_SERVICES)):
        base = {**BASE_HASHES, 'framework/services.jar': services}
        yield name, base
        yield name + '+hchanger-runtime-1', {**base, **RUNTIME_HASHES}


def match_components(observed, *, restoring=()):
    ignored = set(restoring)
    if not ignored.issubset(RUNTIME_HASHES):
        raise ValueError('Chỉ bản khôi phục engine được bỏ qua hash runtime hiện tại')
    if set(observed) != set(BASE_HASHES) - ignored:
        return None
    for name, expected in component_sets():
        if all(observed[key] == expected[key] for key in observed):
            return name
    return None


def android_path(target):
    return ('/' if target.startswith('apex/') else '/system/') + target


def identity_hashes():
    return {android_path(key): value for key, value in BASE_HASHES.items()}


def parse_identity_receipt(output):
    """All components, exact paths, no duplicates, errors or trailing fields."""
    observed = _identity_components(output)
    return match_components(observed) if observed is not None else None


def _identity_components(output):
    if not isinstance(output, str):
        return None
    observed = {}
    paths = {android_path(key): key for key in BASE_HASHES}
    for line in output.splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})\s+(/[^\s]+)', line.strip())
        if not match or match[2] not in paths or paths[match[2]] in observed:
            return None
        observed[paths[match[2]]] = match[1]
    return observed


# Offline-qualified trial pair; recognition is not ART/device acceptance.
SHARED_SNAPSHOT_HASHES = {
    'apex/com.android.art/javalib/core-oj.jar': '7a514c659dd0ce498fd6e4008b2fd1b3bc39d230fec4883888b95302fec46c7c',
    'framework/framework.jar': '7f4224e58057d8ccc93e5ab51db14ed843761283448ea4126dbdf31198b5f9a9',
}


SHARED_SNAPSHOT_CONTRACT = 'extended-exp1+shared-snapshot-candidate-1'
NATIVE6_SNAPSHOT_CONTRACT = 'extended-exp1+shared-snapshot-native6-java-2'
# Offline D8/binary/JAR qualification: es1-java-build-control/attempt07.
# Recognition does not establish ART, GUI or device acceptance.
NATIVE6_SNAPSHOT_HASHES = {
    **SHARED_SNAPSHOT_HASHES,
    'framework/framework.jar': '6e9511b993b90c45fa9c89a19a2e2f354426ac72e4d8114383553ec1cbc978eb',
}
NATIVE6_GPU_HASHES = {
    'lib/libGLESv1_CM.so': '64ab56bb449f7e0416ad9fbbceac388b69f5a45b3aee0a18ece71a44dcab747c',
    'lib64/libGLESv1_CM.so': '49537f224b9f76cb75b3cd0da20361a8149f150b3c7f1c88893daee836fdde19',
    'lib/libGLESv2.so': '97b14a2c0b61c24c392b8ff17a1676359c17ead0a895575fa9e8476c65f41010',
    'lib64/libGLESv2.so': '1d12d4e3186dccb159dad2ccfd7651f4df2feb107b0e6e59bb410f19d1326901',
    'lib/libGLESv3.so': 'dc04e28c03380c10ba82160517a6e8c8d43863fa49292a4eb6ea753a0c03fb9e',
    'lib64/libGLESv3.so': 'd4e69f2b4497e22bdf3502beb3a277ed2e8de2d51ecefb4772be7113c6f9211d',
}
GLES20_VERSION_CONTRACT = 'extended-exp1+shared-snapshot-native6-java-3'
GLES20_VERSION_HASHES = {
    **NATIVE6_SNAPSHOT_HASHES,
    'framework/framework.jar': 'efa8e4fa2b88389c6217161df64617a00cb6f51f186286e885e6e308f8dad4c8',
}
# GLES20 cohort + core-oj rebuilt by scripts/build_runtime_core.py (HChangerNio battery/thermal
# branches). Written via TWRP and booted on SM-G960F 2026-12-02; redirect itself not yet exercised.
BATTERY_THERMAL_CORE_CONTRACT = 'extended-exp1+shared-snapshot-native6-java-4'
BATTERY_THERMAL_CORE_HASHES = {
    **GLES20_VERSION_HASHES,
    'apex/com.android.art/javalib/core-oj.jar': '76fb9520725e078a830d9d3c57a4b930cb48fcb9592f496fce74649b07d3d1ec',
}
# BATTERY_THERMAL_CORE + iccid/imsi/phone hooks via HChangerSim injected into framework.jar.
# Built 2026-12-03 by build_runtime_patch.py upgrade path; installed on SM-G960F 1cc846eb12037ece.
HIM_UPGRADE_CONTRACT = 'extended-exp1+shared-snapshot-native6-java-5'
HIM_UPGRADE_HASHES = {
    **BATTERY_THERMAL_CORE_HASHES,
    'framework/framework.jar': '72d31fb610bdc1cef4986359300b2dd4d160a0bc736af8935cb4d6a2c1697d7e',
}
# HIM_UPGRADE + HChangerWifi/Sensor/Camera helper classes injected (no ROM callers yet).
# Built 2026-12-03 from framework efa8e4fa by build_runtime_patch.py.
HELPERS_CONTRACT = 'extended-exp1+shared-snapshot-native6-java-6'
HELPERS_HASHES = {
    **BATTERY_THERMAL_CORE_HASHES,
    # Corrected 2026-12-08: this must equal data/runtime/manifest.json's own
    # after_sha256 for framework.jar (computed by build_runtime_patch.py from
    # the bytes it actually wrote), not a value transcribed from an earlier
    # build attempt. The two disagreed (b547e663... vs the real 4f55ca84...),
    # which silently breaks mount(..., allow_shared_restore=True) for this
    # contract. Verified against both manifest.json and a pulled device copy.
    'framework/framework.jar': '4f55ca84c60e8280d9cb607b0418721a1c1c8d6bfb858271df84b263b08bb7a9',
}
# BoCai ROM runtime cohort (commit 0cb8be2 "rebuild patches for BoCai ROM base").
# Distinct lineage from java-1..java-6: NIO + battery/thermal live in core-oj
# (0399f922), telephony/sensor/camera in framework.jar (f072a287), and the
# WifiManager.getScanResults hook moved into framework-wifi.jar (aa55a7f5) at the
# apex path. services.jar and the native libs stay at the BASE_HASHES stock bytes.
# Pins equal data/runtime/manifest.json after_sha256 (what build_runtime_patch.py
# wrote) and a device copy pulled from SM-G960F 1cc846eb12037ece after TWRP
# install + Android boot. No GLES/native override: see shared_snapshot_native_hashes.
BOCAI_RUNTIME_CONTRACT = 'extended-exp1+bocai-runtime-1'
BOCAI_RUNTIME_HASHES = {
    'apex/com.android.art/javalib/core-oj.jar': '0399f922093b85e4d2ed369b68ee3b6fb7be17c2b63064db6559723936ebe028',
    'framework/framework.jar': 'f072a2878c6f8a5037e4e5bb8ed902a413f890791be8f44537ac8962f23b5976',
    'apex/com.android.wifi/javalib/framework-wifi.jar': 'aa55a7f52ad807539990f2a72f2fffc75dcd8f09d1c825dbb1dc510d7c7cd665',
}
# BoCai lineage with the openat(I[BII)I) NIO redirect added to core-oj, closing
# the java.nio gap: Android Files.readAllBytes opens via openat, which bypassed
# the UnixPath open() hook (cpu.maxFrequenciesKHz / cpu.identities read stale).
# core-oj rebuilt from stock 5514590d by scripts/build_runtime_core.py at HEAD
# (HChangerNio.redirectAt + runtime_dex.openat_prefix) → a8983d52. This is a FRESH,
# reproducible core, NOT the shipped 0399f922 (which HEAD does not reproduce).
# framework.jar (f072a287) references no sun.nio.fs.HChanger* class, so it is
# unchanged and stays at the BoCai bytes; framework-wifi.jar likewise. Pins equal
# the data/runtime manifest after_sha256. Offline-qualified; device acceptance is
# established only by runtime-install + change + verify on the physical S9.
BOCAI_OPENAT_CONTRACT = 'extended-exp1+bocai-runtime-2'
BOCAI_OPENAT_HASHES = {
    'apex/com.android.art/javalib/core-oj.jar': 'a8983d5243f6029d04fff577e4ce6db19772292da268f9a7968fbc2eb13720a3',
    'framework/framework.jar': 'f072a2878c6f8a5037e4e5bb8ed902a413f890791be8f44537ac8962f23b5976',
    'apex/com.android.wifi/javalib/framework-wifi.jar': 'aa55a7f52ad807539990f2a72f2fffc75dcd8f09d1c825dbb1dc510d7c7cd665',
}


def shared_snapshot_sets():
    """Named complete cohorts; new builds require independently qualified pins."""
    yield SHARED_SNAPSHOT_CONTRACT, {**BASE_HASHES, **SHARED_SNAPSHOT_HASHES}
    yield NATIVE6_SNAPSHOT_CONTRACT, {**BASE_HASHES, **NATIVE6_SNAPSHOT_HASHES}
    yield GLES20_VERSION_CONTRACT, {**BASE_HASHES, **GLES20_VERSION_HASHES}
    yield BATTERY_THERMAL_CORE_CONTRACT, {**BASE_HASHES, **BATTERY_THERMAL_CORE_HASHES}
    yield HIM_UPGRADE_CONTRACT, {**BASE_HASHES, **HIM_UPGRADE_HASHES}
    yield HELPERS_CONTRACT, {**BASE_HASHES, **HELPERS_HASHES}
    yield BOCAI_RUNTIME_CONTRACT, {**BASE_HASHES, **BOCAI_RUNTIME_HASHES}
    yield BOCAI_OPENAT_CONTRACT, {**BASE_HASHES, **BOCAI_OPENAT_HASHES}


def shared_snapshot_hashes(contract=SHARED_SNAPSHOT_CONTRACT):
    for name, components in shared_snapshot_sets():
        if name == contract:
            return {key: components[key] for key in SHARED_SNAPSHOT_HASHES}
    raise ValueError('Unknown shared snapshot contract')


def is_shared_snapshot_contract(contract):
    return any(contract == name for name, _ in shared_snapshot_sets())


def shared_snapshot_native_hashes(contract):
    if not is_shared_snapshot_contract(contract):
        raise ValueError('Unknown shared snapshot contract')
    return dict(NATIVE6_GPU_HASHES) if contract in (NATIVE6_SNAPSHOT_CONTRACT,GLES20_VERSION_CONTRACT,BATTERY_THERMAL_CORE_CONTRACT,HIM_UPGRADE_CONTRACT,HELPERS_CONTRACT) else {}


def match_shared_snapshot_components(observed, *, restoring=()):
    ignored = set(restoring)
    if not ignored.issubset(SHARED_SNAPSHOT_HASHES):
        raise ValueError('Only verified boot-library restoration may omit component hashes')
    if set(observed) != set(BASE_HASHES) - ignored:
        return None
    for name, expected in shared_snapshot_sets():
        if all(observed[key] == expected[key] for key in observed):
            return name
    return None


def parse_shared_snapshot_receipt(output):
    """Recognize the entire pinned cohort, never just the two boot JARs."""
    observed = _identity_components(output)
    return match_shared_snapshot_components(observed) if observed is not None else None
