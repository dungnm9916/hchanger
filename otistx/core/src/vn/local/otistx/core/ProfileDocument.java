package vn.local.otistx.core;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** Structural draft-profile-document-1 validation; never activation authorization.
 * Input is an already decoded Map. The transport must reject duplicate JSON keys
 * and enforce its raw byte budget before constructing that Map.
 */
public final class ProfileDocument {
    public static final int MAX_BYTES = 262144;
    public static final List<String> SECTIONS = Collections.unmodifiableList(Arrays.asList(
            "identity", "build", "os", "hardware", "cpu", "gpu", "memory", "storage", "display",
            "identifiers", "telephony", "wifi", "wifi_runtime", "bluetooth", "network", "locale",
            "timezone", "system_metadata", "battery"));
    private static final Set<String> FIELDS = Collections.unmodifiableSet(new LinkedHashSet<String>(Arrays.asList(
            "schema_version", "profile_id", "profile_version", "name", "created_at", "updated_at",
            "template_id", "sections", "reference_evidence")));
    private static final Pattern IDENTIFIER = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.-]{0,127}");
    private static final Pattern TIMESTAMP = Pattern.compile("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,6})?(?:Z|[+-](?:(?:0[0-9]|1[0-7]):[0-5][0-9]|18:00))");
    private final Map<String, Object> values;
    private final String id;
    private final long version;

    private ProfileDocument(Map<String, Object> detached, String id, long version) {
        // Keep integer metadata typed across values()->assess() round trips.
        Map<String, Object> copy = new LinkedHashMap<String, Object>(detached);
        copy.put("schema_version", Integer.valueOf(1));
        copy.put("profile_version", Long.valueOf(version));
        values = Collections.unmodifiableMap(copy);
        this.id = id;
        this.version = version;
    }

    public Map<String, Object> values() { return values; }

    /** Complete replacement payload, only section content; no previous Profile input. */
    public Profile compileToProfile() {
        @SuppressWarnings("unchecked")
        Map<String, Object> sections = (Map<String, Object>) values.get("sections");
        return Profile.of(id, version, sections);
    }

    public static final class Assessment {
        private final List<String> errors;
        private final List<String> warnings;
        private final ProfileDocument document;
        private Assessment(List<String> errors, List<String> warnings, ProfileDocument document) {
            this.errors = Collections.unmodifiableList(new ArrayList<String>(errors));
            this.warnings = Collections.unmodifiableList(new ArrayList<String>(warnings));
            this.document = document;
        }
        public boolean structurallyValid() { return errors.isEmpty(); }
        public String status() { return structurallyValid() ? "STRUCTURALLY_VALID" : "STRUCTURALLY_INVALID"; }
        public String contractVersion() { return "draft-profile-document-1"; }
        public List<String> errors() { return errors; }
        public List<String> warnings() { return warnings; }
        public boolean activationAllowed() { return false; }
        public String platformValidation() { return "NOT_RUN"; }
        public String referenceAuthenticity() { return "NOT_VERIFIED"; }
        public String semanticConsistency() { return "NOT_EVALUATED"; }
        public String deviceAcceptance() { return "NOT_RUN"; }
        public ProfileDocument document() {
            if (document == null) throw new IllegalStateException("structurally invalid profile document");
            return document;
        }
    }

    public static Assessment assess(Map<String, ?> input) {
        List<String> errors = new ArrayList<String>();
        List<String> warnings = new ArrayList<String>();
        Map<String, Object> detached;
        try {
            if (input == null) throw new IllegalArgumentException("object is null");
            input = new LinkedHashMap<String, Object>(input);
            detached = freezeDomain(input);
        } catch (IllegalArgumentException invalid) {
            errors.add(invalid.getMessage());
            return new Assessment(errors, warnings, null);
        }
        for (String field : FIELDS) if (!input.containsKey(field)) errors.add("Missing field: " + field);
        for (String field : detached.keySet()) if (!FIELDS.contains(field)) errors.add("Unknown or service-owned field: " + field);
        Long schema = integer(input.get("schema_version"));
        if (schema == null || schema.longValue() != 1) errors.add("schema_version must be integer 1");
        Object idValue = input.get("profile_id");
        String id = idValue instanceof String ? (String) idValue : null;
        if (!identifier(id) || "NONE".equals(id)) errors.add("profile_id invalid or reserved");
        Long version = integer(input.get("profile_version"));
        if (version == null || version.longValue() < 1) errors.add("profile_version must be a positive signed-64-bit integer");
        Object name = input.get("name");
        if (!(name instanceof String) || blank((String) name)
                || ((String) name).codePointCount(0, ((String) name).length()) > 128) {
            errors.add("name must contain 1..128 characters");
        }
        OffsetDateTime created = date(input.get("created_at"));
        OffsetDateTime updated = date(input.get("updated_at"));
        if (created == null) errors.add("created_at must be an ISO date-time with timezone");
        if (updated == null) errors.add("updated_at must be an ISO date-time with timezone");
        if (created != null && updated != null && updated.toInstant().isBefore(created.toInstant())) errors.add("updated_at precedes created_at");
        Object template = input.get("template_id");
        if (template != null && (!(template instanceof String) || !identifier((String) template))) errors.add("template_id must be null or an identifier");
        Object rawSections = detached.get("sections");
        if (!(rawSections instanceof Map<?, ?>)) errors.add("sections must be an object");
        else {
            Map<?, ?> sections = (Map<?, ?>) rawSections;
            for (String key : SECTIONS) {
                if (!sections.containsKey(key)) errors.add("Missing section: " + key);
                else if (!(sections.get(key) instanceof Map<?, ?>)) errors.add("Section must be an object: " + key);
                else if (((Map<?, ?>) sections.get(key)).isEmpty()) warnings.add("Empty section: " + key);
            }
            for (Object key : sections.keySet()) if (!SECTIONS.contains(key)) errors.add("Unknown section: " + key);
        }
        Object evidence = detached.get("reference_evidence");
        boolean evidenceValid = evidence instanceof List<?> && ((List<?>) evidence).size() <= 256;
        if (evidenceValid) for (Object item : (List<?>) evidence) if (!(item instanceof Map<?, ?>)) evidenceValid = false;
        if (!evidenceValid) errors.add("reference_evidence must be an array of at most 256 objects");
        if (evidence == null || evidence instanceof List<?> && ((List<?>) evidence).isEmpty()) warnings.add("No reference evidence supplied");
        ProfileDocument document = errors.isEmpty() ? new ProfileDocument(detached, id, version.longValue()) : null;
        return new Assessment(errors, warnings, document);
    }

    /** Exact decoded object domain/budgets only; no 17-section metadata, reference or activation validation. */
    public static Map<String, Object> freezeDomain(Map<String, ?> input) {
        Map<String, Object> detached = JsonValues.freezeObject(input);
        jsonBytes(detached, 0, new long[] {0});
        return detached;
    }

    private static boolean identifier(String value) { return value != null && IDENTIFIER.matcher(value).matches(); }

    private static Long integer(Object value) {
        if (value instanceof Byte || value instanceof Short || value instanceof Integer || value instanceof Long) return Long.valueOf(((Number) value).longValue());
        if (value instanceof BigInteger) {
            try { return Long.valueOf(((BigInteger) value).longValueExact()); }
            catch (ArithmeticException outsideLong) { return null; }
        }
        return null; // No boolean, string, floating-point or decimal coercion.
    }

    private static boolean blank(String value) {
        if (value.isEmpty()) return true;
        for (int offset = 0; offset < value.length();) {
            int cp = value.codePointAt(offset);
            if (!Character.isWhitespace(cp) && !Character.isSpaceChar(cp) && cp != 0x85) return false;
            offset += Character.charCount(cp);
        }
        return true;
    }

    private static OffsetDateTime date(Object value) {
        if (!(value instanceof String)) return null;
        String text = (String) value;
        if (!TIMESTAMP.matcher(text).matches()) return null;
        try {
            OffsetDateTime parsed = OffsetDateTime.parse(text);
            return parsed.getYear() >= 1 ? parsed : null;
        }
        catch (DateTimeParseException malformed) { return null; }
    }

    /** Compact UTF-8 JSON encoding budget of the detached value, not raw transport bytes. */
    private static void jsonBytes(Object value, int depth, long[] bytes) {
        if (value == null) add(bytes, 4);
        else if (value instanceof Boolean) add(bytes, ((Boolean) value).booleanValue() ? 4 : 5);
        else if (value instanceof String) stringBytes((String) value, bytes);
        else if (value instanceof BigDecimal) add(bytes, ((BigDecimal) value).toPlainString().length());
        else {
            if (depth >= 64) throw new IllegalArgumentException("JSON nesting exceeds 64 containers");
            add(bytes, 2);
            boolean comma = false;
            if (value instanceof Map<?, ?>) {
                for (Map.Entry<?, ?> item : ((Map<?, ?>) value).entrySet()) {
                    if (comma) add(bytes, 1);
                    stringBytes((String) item.getKey(), bytes); add(bytes, 1);
                    jsonBytes(item.getValue(), depth + 1, bytes); comma = true;
                }
            } else {
                for (Object item : (List<?>) value) {
                    if (comma) add(bytes, 1);
                    jsonBytes(item, depth + 1, bytes); comma = true;
                }
            }
        }
    }

    private static void stringBytes(String value, long[] bytes) {
        add(bytes, 2);
        for (int offset = 0; offset < value.length();) {
            char ch = value.charAt(offset);
            if (Character.isHighSurrogate(ch)) {
                if (offset + 1 >= value.length() || !Character.isLowSurrogate(value.charAt(offset + 1))) throw new IllegalArgumentException("unpaired UTF-16 surrogate");
                add(bytes, 4); offset += 2;
            } else {
                if (Character.isLowSurrogate(ch)) throw new IllegalArgumentException("unpaired UTF-16 surrogate");
                if (ch == '"' || ch == '\\' || ch == '\b' || ch == '\f' || ch == '\n' || ch == '\r' || ch == '\t') add(bytes, 2);
                else if (ch < 0x20) add(bytes, 6);
                else add(bytes, ch <= 0x7f ? 1 : ch <= 0x7ff ? 2 : 3);
                offset++;
            }
        }
    }

    private static void add(long[] bytes, int amount) {
        bytes[0] += amount;
        if (bytes[0] > MAX_BYTES) throw new IllegalArgumentException("Profile exceeds compact UTF-8 JSON byte budget");
    }
}
