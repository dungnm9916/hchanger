package vn.local.otistx.platform;

import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;
import vn.local.otistx.core.ProfileDocument;

/** Internal candidate subset mapping, not full17-section support or activation authority.
 * Complete replacement only: omitted native/raw-kernel fields compile to ABSENT.
 * Never use for partial updates. Unsupported fields fail explicitly.
 * Document structural assessment does not establish
 * reference authenticity, source admission or consumer/provider readiness.
 */
public final class ProfileDocumentLegacyAdapter {
    private ProfileDocumentLegacyAdapter() {}
    private static final Set<String> BUILD = keys("brand device fingerprint id incremental manufacturer model product");
    private static final Set<String> OS = keys("release security_patch sdk");
    private static final Set<String> HARDWARE_ID = keys("platform soc.manufacturer sensor.samsungMetadata");
    private static final Set<String> HARDWARE = keys("hardware.bound hardware.brand hardware.gpu.renderer hardware.gpu.vendor hardware.gpu.version hardware.model hardware.preview hardware.product");
    private static final Set<String> GPU_ID = keys("gpu.renderer gpu.vendor gpu.version");
    private static final Set<String> GPU_NATIVE = keys("GLVendor GLRender GLVersion");
    private static final Set<String> CPU = keys("cpu.coreCount cpu.enabled cpu.frequencyAvailable cpu.identities cpu.maxFrequenciesKHz cpu.procAvailable cpu.referenceStatus cpu.source cpu.sourceSha256");
    private static final Set<String> MEMORY = keys("memory.enabled memory.reference memory.totalBytes");
    private static final Set<String> DISPLAY = keys("display.dpi display.enabled display.height display.width");
    private static final Set<String> IDENTIFIERS = keys("SerialNo IMEI Meid SimSerial SubscriberId IccSerialNumber");
    private static final Set<String> TELEPHONY_ID = keys("operator.mode operator.name operator.numeric");
    private static final Set<String> TELEPHONY_NATIVE = keys("SimOperator SimOperatorName CountryCode PhoneNumber PhoneNumberMsisdn");
    private static final Set<String> WIFI = keys("wifiName BSSID wifiMac");
    private static final Set<String> WIFI_RUNTIME = keys("wifi.enabled wifi.scanList");
    private static final Set<String> BATTERY = keys("battery.enabled battery.cycleCount battery.designCapacityMah battery.temperatureTenths battery.voltageMv");
    private static final Set<String> KERNEL = keys("kernel.builder kernel.enabled kernel.legacyEnabled kernel.release kernel.releaseOnly kernel.uptimeBaseMillis kernel.version");
    private static Set<String> keys(String words) {
        return Collections.unmodifiableSet(new LinkedHashSet<>(Arrays.asList(words.split(" "))));
    }

    private static String section(String family) {
        if (family.equals("kernel")) return "system_metadata";
        if (family.equals("wifi")) return "wifi_runtime";
        return family;
    }

    /** Maps explicit fields only. Call compile/compileFragments for existing consumer validation.
     * Runtime tag and rewrite flags are explicit compatibility inputs, not document defaults.
     */
    public static SourceAwareBuildProjection.ProducerInputs inputs(ProfileDocument document,
            String runtimeTag, boolean ensureIpv6, boolean ensureRild) {
        if (document == null) throw new IllegalArgumentException("document required");
        Map<String,String> build = new LinkedHashMap<>(), identity = new LinkedHashMap<>();
        Map<String,String> extended = new LinkedHashMap<>(), nativeValues = new LinkedHashMap<>();
        Object raw = document.values().get("sections");
        if (!(raw instanceof Map<?,?>)) throw new IllegalArgumentException("sections object required");
        Map<?,?> sections = (Map<?,?>) raw;
        for (String section : ProfileDocument.SECTIONS) {
            Object value = sections.get(section);
            if (!(value instanceof Map<?,?>)) throw new IllegalArgumentException(section + ": object required");
            for (Map.Entry<?,?> entry : ((Map<?,?>)value).entrySet()) {
                String path = section + "." + entry.getKey();
                if (!(entry.getKey() instanceof String) || !(entry.getValue() instanceof String))
                    throw new IllegalArgumentException(path + ": string field required");
                String key = (String)entry.getKey(), text = (String)entry.getValue();
                Map<String,String> destination = null; String target = key;
                switch (section) {
                    case "build": if (BUILD.contains(key)) destination = build; break;
                    case "os": if (OS.contains(key)) destination = build; break;
                    case "identity":
                        if (key.equals("model")) destination = identity;
                        else if (key.equals("native.model")) { destination = nativeValues; target = "model"; }
                        break;
                    case "hardware":
                        if (HARDWARE_ID.contains(key)) destination = identity;
                        else if (HARDWARE.contains(key)) destination = extended;
                        break;
                    case "gpu":
                        if (GPU_ID.contains(key)) destination = identity;
                        else if (GPU_NATIVE.contains(key)) destination = nativeValues;
                        break;
                    case "cpu": if (CPU.contains(key)) destination = extended; break;
                    case "memory": if (MEMORY.contains(key)) destination = extended; break;
                    case "display": if (DISPLAY.contains(key)) destination = extended; break;
                    case "identifiers": if (IDENTIFIERS.contains(key)) destination = nativeValues; break;
                    case "telephony":
                        if (TELEPHONY_ID.contains(key)) destination = identity;
                        else if (TELEPHONY_NATIVE.contains(key)) destination = nativeValues;
                        break;
                    case "wifi": if (WIFI.contains(key)) destination = nativeValues; break;
                    case "wifi_runtime": if (WIFI_RUNTIME.contains(key)) destination = extended; break;
                    case "battery": if (BATTERY.contains(key)) destination = extended; break;
                    case "system_metadata": if (KERNEL.contains(key)) destination = extended; break;
                    default: break; // Explicitly empty-only capability gaps.
                }
                if (destination == null) throw new IllegalArgumentException(path + ": unsupported field");
                if (destination.put(target,text) != null)
                    throw new IllegalArgumentException(path + ": duplicate producer target");
            }
        }
        requireMode(extended, "cpu.enabled", "cpu.cpu.enabled", "true", "false");
        requireMode(identity, "operator.mode", "telephony.operator.mode", "physical", "virtual");
        for (String family : Arrays.asList("memory", "display", "kernel", "battery", "wifi")) {
            for (String key : extended.keySet()) {
                if (key.startsWith(family + ".") && !extended.containsKey(family + ".enabled"))
                    throw new IllegalArgumentException(section(family)
                            + "." + family + ".enabled: explicit flag required for family fields");
            }
        }
        if (identity.containsKey("model") && build.containsKey("model")
                && !identity.get("model").equals(build.get("model")))
            throw new IllegalArgumentException("identity.model: conflicts with build.model");
        return new SourceAwareBuildProjection.ProducerInputs(build, identity, extended, nativeValues,
                Collections.emptyMap(), Collections.emptyMap(), Collections.emptyMap(),
                runtimeTag, ensureIpv6, ensureRild);
    }

    private static void requireMode(Map<String,String> values, String key, String path,
                                    String first, String second) {
        String value = values.get(key);
        if (!first.equals(value) && !second.equals(value))
            throw new IllegalArgumentException(path + ": explicit " + first + "/" + second + " required");
    }

    /** Pure byte composition through existing consumer gates; no IO or publication. */
    public static SourceAwareBuildProjection.Result compile(Map<String,byte[]> sources, byte[] manifestRaw,
            ProfileDocument document, String runtimeTag, boolean ensureIpv6, boolean ensureRild) {
        return SourceAwareBuildProjection.compileFragments(sources, manifestRaw,
                inputs(document,runtimeTag,ensureIpv6,ensureRild));
    }

    /** Compile against the one complete captured frame. The caller must first
     * establish its recovery identity, freshness and DE admission independently.
     */
    public static SourceAwareBuildProjection.Result compileCaptured(
            RecoverySourceFrame.Complete frame, ProfileDocument document,
            String runtimeTag, boolean ensureIpv6, boolean ensureRild) {
        if (frame == null) throw new IllegalArgumentException("complete captured frame required");
        SourceAwareBuildProjection.ProducerInputs selected =
                inputs(document, runtimeTag, ensureIpv6, ensureRild);
        ProjectionArtifact.Preimage manifest = frame.preimages().get(
                "etc/HChangerRuntime/managed-properties.json");
        if (manifest == null) throw new IllegalArgumentException("manifest observation required");
        byte[] raw = manifest.isAbsent() ? null : manifest.bytes();
        SourceAwareBuildProjection.Result compiled = SourceAwareBuildProjection.compileFragments(
                SourceAwareBuildProjection.capturedBuildSources(frame, selected), raw, selected);
        compiled.requireMatchingPreimages(frame.preimages());
        return compiled;
    }
}
