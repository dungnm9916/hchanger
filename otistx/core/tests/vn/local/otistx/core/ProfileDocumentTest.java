package vn.local.otistx.core;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Production validator tests; synthetic verification calls are model events only. */
public final class ProfileDocumentTest {
    private static int checks;
    private static int cases;
    private ProfileDocumentTest() { }

    private static void check(boolean condition, String message) {
        checks++;
        if (!condition) throw new AssertionError(message);
    }
    private static Map<String, Object> object() { return new LinkedHashMap<String, Object>(); }
    private static Map<String, Object> document() {
        Map<String, Object> value = object();
        value.put("schema_version", 1); value.put("profile_id", "test.profile-1");
        value.put("profile_version", 1L); value.put("name", "Test profile");
        value.put("created_at", "2026-10-26T08:00:00+07:00");
        value.put("updated_at", "2026-10-26T01:00:00Z"); value.put("template_id", null);
        Map<String, Object> sections = object();
        for (String section : ProfileDocument.SECTIONS) sections.put(section, object());
        value.put("sections", sections); value.put("reference_evidence", new ArrayList<Object>());
        return value;
    }
    @SuppressWarnings("unchecked")
    private static Map<String, Object> sections(Map<String, Object> doc) { return (Map<String, Object>) doc.get("sections"); }
    @SuppressWarnings("unchecked")
    private static Map<String, Object> identity(Map<String, Object> doc) { return (Map<String, Object>) sections(doc).get("identity"); }
    private static void invalid(Map<String, Object> value, String label) {
        cases++;
        ProfileDocument.Assessment result = ProfileDocument.assess(value);
        check(!result.structurallyValid() && !result.errors().isEmpty(), label);
        check(!result.activationAllowed() && "NOT_RUN".equals(result.platformValidation()), label + " cannot authorize");
        try { result.document(); throw new AssertionError(label + " returned invalid document"); }
        catch (IllegalStateException expected) { checks++; }
    }
    private static void valid(Map<String, Object> value, String label) {
        cases++;
        ProfileDocument.Assessment result = ProfileDocument.assess(value);
        check(result.structurallyValid(), label + ": " + result.errors());
        check(!result.activationAllowed(), "structural result never authorizes");
        check("NOT_VERIFIED".equals(result.referenceAuthenticity()), "no authenticity claim");
        check("NOT_EVALUATED".equals(result.semanticConsistency()), "no semantic claim");
        check("NOT_RUN".equals(result.deviceAcceptance()), "no device claim");
    }
    private static String repeat(String value, int count) {
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < count; i++) out.append(value);
        return out.toString();
    }

    private static void fields() {
        Map<String, Object> base = document(); valid(base, "all sections empty is structurally valid only");
        ProfileDocument.Assessment empty = ProfileDocument.assess(base);
        int sectionCount = ProfileDocument.SECTIONS.size();
        check(empty.warnings().size() == sectionCount + 1, "every empty section + missing evidence warnings");
        check(empty.document().compileToProfile().fields().size() == sectionCount, "compiled exact section payload");
        valid(empty.document().values(), "immutable document integer metadata round trip");
        for (String field : Arrays.asList("schema_version", "profile_id", "profile_version", "name", "created_at", "updated_at", "template_id", "sections", "reference_evidence")) {
            Map<String, Object> input = document(); input.remove(field); invalid(input, "missing " + field);
        }
        for (String field : Arrays.asList("active", "verified", "generation", "activation_allowed", "profile", "draft_format", "surprise")) {
            Map<String, Object> input = document(); input.put(field, true); invalid(input, "unknown/service-owned " + field);
        }
        for (Object value : Arrays.asList(Boolean.TRUE, "1", Double.valueOf(1), new BigDecimal("1"), Integer.valueOf(2))) {
            Map<String, Object> input = document(); input.put("schema_version", value); invalid(input, "strict schema type/value");
        }
        for (Object value : Arrays.asList(Boolean.TRUE, "1", Double.valueOf(1), new BigDecimal("1"), Long.valueOf(0), Long.valueOf(-1), BigInteger.valueOf(Long.MAX_VALUE).add(BigInteger.ONE))) {
            Map<String, Object> input = document(); input.put("profile_version", value); invalid(input, "strict signed64 version");
        }
        base = document(); base.put("profile_version", Long.MAX_VALUE); valid(base, "Long max version");
        base = document(); base.put("profile_version", BigInteger.ONE); valid(base, "BigInteger in Long range");
        for (String id : Arrays.asList("NONE", "", " bad", "bad ", "bad/id", "-bad", repeat("a", 129), "máy")) {
            Map<String, Object> input = document(); input.put("profile_id", id); invalid(input, "identifier reserved/format/limit");
        }
        base = document(); base.put("profile_id", repeat("a", 128)); valid(base, "ID max128");
        for (Object name : Arrays.asList("", " \t\n", "\u00a0\u0085", repeat("a", 129), Integer.valueOf(1))) {
            Map<String, Object> input = document(); input.put("name", name); invalid(input, "name blank/limit/type");
        }
        base = document(); base.put("name", repeat("\ud83d\ude80", 128)); valid(base, "128 Unicode codepoints");
        base = document(); base.put("template_id", "NONE"); valid(base, "NONE reserved only profile ID");
        for (Object value : Arrays.asList("", "bad/id", Boolean.TRUE)) {
            Map<String, Object> input = document(); input.put("template_id", value); invalid(input, "template identifier");
        }
    }

    private static void datesAndSections() {
        for (Object value : Arrays.asList("2026-10-26T08:00:00", "2026-02-30T08:00:00Z", "bad", Boolean.TRUE,
                "2026-10-26 08:00:00+07:00", "20261026T080000Z", "2026-W44-1T08:00:00Z",
                "2026-10-26T08:00Z", "2026-10-26T08:00:00z", "2026-10-26T08:00:00+07:00:01",
                "2026-10-26T08:00:00+00:60",
                "2026-10-26T08:00:00+18:01", "2026-10-26T08:00:00-19:00", "2026-10-26T08:00:00.1234567Z",
                "2026-10-26T24:00:00Z", "2026-10-26T08:00:60Z", "0000-10-26T08:00:00Z")) {
            Map<String, Object> input = document(); input.put("created_at", value); invalid(input, "aware ISO date");
        }
        Map<String, Object> input = document(); input.put("updated_at", "2026-10-26T00:59:59.999999Z"); invalid(input, "date instant ordering");
        input = document(); input.put("updated_at", "2026-10-26T02:00:00+01:00"); valid(input, "equal instants different offsets");
        for (String stamp : Arrays.asList("2026-10-26T08:00:00+18:00", "2026-10-26T08:00:00-18:00",
                "2026-10-26T08:00:00.1Z", "2026-10-26T08:00:00.123456Z", "0001-01-01T00:00:00Z")) {
            input = document(); input.put("created_at", stamp); input.put("updated_at", stamp); valid(input, "timestamp subset boundary");
        }
        input = document(); input.put("sections", new ArrayList<Object>()); invalid(input, "sections not object");
        for (String section : ProfileDocument.SECTIONS) {
            input = document(); sections(input).remove(section); invalid(input, "missing section " + section);
        }
        input = document(); sections(input).put("gps", object()); invalid(input, "unknown section");
        input = document(); sections(input).put("identity", null); invalid(input, "section must object");
        input = document(); input.put("reference_evidence", Arrays.asList("not object")); invalid(input, "evidence array objects");
        input = document(); input.put("reference_evidence", object()); invalid(input, "evidence not array");
        List<Object> evidence = new ArrayList<Object>();
        for (int i = 0; i < 256; i++) evidence.add(object());
        input = document(); input.put("reference_evidence", evidence); valid(input, "256 evidence objects unauthenticated");
        evidence.add(object()); invalid(input, "257 evidence objects");
    }

    private static void jsonBoundaries() {
        invalid(null, "null document");
        for (Object value : Arrays.asList(Double.NaN, Double.POSITIVE_INFINITY, Float.NEGATIVE_INFINITY, new Object(), "\ud800", "\udc00")) {
            Map<String, Object> input = document(); identity(input).put("value", value); invalid(input, "JSON type/finite/UTF8");
        }
        Map<String, Object> input = document(); identity(input).put("\ud800", 1); invalid(input, "UTF8 object key");
        input = document(); identity(input).put("loop", input); invalid(input, "cyclic JSON");
        input = document(); identity(input).put("string", repeat("a", 65537)); invalid(input, "existing core string guard");
        input = document(); identity(input).put("number", new BigDecimal("1E+1001")); invalid(input, "existing core number guard");
        for (int levels : Arrays.asList(61, 62)) {
            input = document(); Object nested = "leaf";
            for (int i = 0; i < levels; i++) nested = Collections.singletonMap("x", nested);
            identity(input).put("deep", nested);
            if (levels == 61) valid(input, "64 containers inclusive"); else invalid(input, "65 containers rejected");
        }
        // Find the exact compact UTF8 envelope boundary using a bounded padding field.
        input = document();
        for (int i = 0; i < 4; i++) identity(input).put("chunk" + i, repeat("a", 60000));
        int low = 0, high = 30000;
        while (low + 1 < high) {
            int mid = (low + high) / 2; identity(input).put("padding", repeat("b", mid));
            if (ProfileDocument.assess(input).structurallyValid()) low = mid; else high = mid;
        }
        identity(input).put("padding", repeat("b", low)); valid(input, "262144 compact bytes allowed");
        identity(input).put("padding", repeat("b", high)); invalid(input, "262145 compact bytes rejected");
        check(high == low + 1 && low > 20000, "boundary search meaningful");
        // Independent Python json.dumps(separators=(',', ':'), ensure_ascii=False)
        // measured this fixed fixture at240536bytes without padding
        // (240505 + 31 for the empty ,"wifi_runtime":{} and ,"battery":{} sections).
        check(low == 21608, "independent compact JSON byte-boundary golden");
        for (String token : Arrays.asList("-0.0", "0e1000", "0e-1000", "1.2300", "1e1000", "10e999", "1000e997")) {
            input = document(); identity(input).put("decimal", new BigDecimal(token));
            valid(input, "normalization stays in domain " + token);
            ProfileDocument doc = ProfileDocument.assess(input).document();
            Profile profile = doc.compileToProfile();
            check(JsonValues.freezeObject(profile.fields()).equals(profile.fields()), "freeze idempotent " + token);
            check(Profile.of(profile.profileId(), profile.profileVersion(), profile.fields()).contentSha256().equals(profile.contentSha256()), "Profile recompile stable " + token);
            check(ProfileDocument.assess(doc.values()).structurallyValid(), "document reassess stable " + token);
        }
        for (String token : Arrays.asList("10e1000", "1000e1000", "1000.00e1000", "0e1001", "0e-1001", "1e1001", "1e-1001")) {
            input = document(); identity(input).put("decimal", new BigDecimal(token));
            invalid(input, "before/after normalization limits " + token);
        }
    }

    @SuppressWarnings("unchecked")
    private static void detachAndCompile() {
        Map<String, Object> input = document();
        List<Object> nested = new ArrayList<Object>(); nested.add("before");
        identity(input).put("list", nested); identity(input).put("model", "fictional");
        ProfileDocument.Assessment result = ProfileDocument.assess(input);
        ProfileDocument doc = result.document(); Profile profile = doc.compileToProfile(); cases++;
        nested.set(0, "after"); identity(input).put("model", "changed"); input.put("name", "changed");
        Map<String, Object> compiledIdentity = (Map<String, Object>) profile.fields().get("identity");
        check("fictional".equals(compiledIdentity.get("model")), "detached nested map");
        check("before".equals(((List<?>) compiledIdentity.get("list")).get(0)), "detached list");
        check(!profile.fields().containsKey("name") && !profile.fields().containsKey("reference_evidence") && !profile.fields().containsKey("profile_version"), "metadata never in overrides");
        check(!result.activationAllowed(), "fictional model structural validity not acceptance");
        try { doc.values().put("active", true); throw new AssertionError("mutable doc"); } catch (UnsupportedOperationException expected) { checks++; }
        try { compiledIdentity.put("model", "mutated"); throw new AssertionError("mutable fields"); } catch (UnsupportedOperationException expected) { checks++; }
        try { result.warnings().clear(); throw new AssertionError("mutable warnings"); } catch (UnsupportedOperationException expected) { checks++; }
        Map<String, Object> b = document(); b.put("profile_id", "B");
        Profile bProfile = ProfileDocument.assess(b).document().compileToProfile();
        ActivationEngine engine = new ActivationEngine();
        commitModelEvent(engine, "A", profile);
        commitModelEvent(engine, "B", bProfile);
        check(((Map<?, ?>) engine.effective().profile().fields().get("identity")).isEmpty(), "A to B omitted fields never inherit");
        Profile real = Profile.realMode();
        commitModelEvent(engine, "NONE", real);
        check(engine.effective().profile().isRealMode() && engine.effective().profile().fields().isEmpty(), "NONE RealMode unchanged");
        check(engine.effective().generation() == 3, "monotonic publication model unchanged");
    }

    private static void commitModelEvent(ActivationEngine engine, String id, Profile profile) {
        long generation = engine.effective().generation();
        engine.begin(id, generation, profile, false); engine.startApply(id, generation);
        engine.applied(id, generation); engine.verificationSucceeded(id, generation + 1);
    }

    public static void main(String[] args) {
        fields(); datesAndSections(); jsonBoundaries(); detachAndCompile();
        System.out.println("ProfileDocumentTest PASS cases=" + cases + " assertions=" + checks + " Android=NOT_RUN");
    }
}
