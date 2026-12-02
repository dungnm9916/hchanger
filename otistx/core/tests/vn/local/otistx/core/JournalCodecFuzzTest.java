package vn.local.otistx.core;

import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

/** Fixed-size, fixed-seed corpus against the production decoder, including valid checksums. */
public final class JournalCodecFuzzTest {
    private static final long SEED = 0x4f54495354584a31L;
    private static final long MAGIC = 0x4f54495354584a31L;
    private static final long TIME_LIMIT_NANOS = 60L * 1000 * 1000 * 1000;
    private static final long START = System.nanoTime();
    private static Path corpus;
    private static final StringBuilder manifest = new StringBuilder();
    private static int assertions;
    private static int targeted;
    private static int generated;
    private static int mutated;
    private static int randomPayloads;
    private static int innerTruncations;
    private static int accepted;
    private static int rejected;
    private interface BytesWriter { void write(DataOutputStream out) throws IOException; }

    private static void check(boolean condition, String reason) {
        assertions++; if (!condition) throw new AssertionError(reason);
    }
    private static byte[] data(BytesWriter writer) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        DataOutputStream out = new DataOutputStream(bytes); writer.write(out); out.flush(); return bytes.toByteArray();
    }
    private static byte[] envelope(byte[] payload, int version) throws Exception {
        byte[] checked = data(out -> { out.writeLong(MAGIC); out.writeInt(version); out.writeInt(payload.length); out.write(payload); });
        byte[] result = Arrays.copyOf(checked, checked.length + 32);
        System.arraycopy(MessageDigest.getInstance("SHA-256").digest(checked), 0, result, checked.length, 32);
        return result;
    }
    private static void string(DataOutputStream out, String text) throws IOException {
        out.writeInt(text.length()); for (int i = 0; i < text.length(); i++) out.writeChar(text.charAt(i));
    }
    private static byte[] beginValue(BytesWriter value) throws Exception {
        return envelope(data(out -> {
            out.writeLong(0); out.writeInt(1); out.writeByte(1); string(out, "a"); out.writeLong(0);
            out.writeByte(0); out.writeByte(0); string(out, "A"); out.writeLong(1); value.write(out);
        }), 1);
    }
    private static byte[] oneField(BytesWriter value) throws Exception {
        return beginValue(out -> { out.writeByte(5); out.writeInt(1); string(out, "x"); value.write(out); });
    }
    private static void rawNumber(DataOutputStream out, String text) throws IOException { out.writeByte(4); string(out, text); }
    private static byte[] changed(byte[] original, int offset, int value) throws Exception {
        byte[] copy = original.clone(); ByteBuffer.wrap(copy).putInt(offset, value); rehash(copy); return copy;
    }
    private static void rehash(byte[] bytes) throws Exception {
        byte[] hash = MessageDigest.getInstance("SHA-256").digest(Arrays.copyOf(bytes, bytes.length - 32));
        System.arraycopy(hash, 0, bytes, bytes.length - 32, 32);
    }
    private static boolean checksumValid(byte[] bytes) throws Exception {
        if (bytes.length < 32) return false;
        return MessageDigest.isEqual(Arrays.copyOfRange(bytes, bytes.length - 32, bytes.length),
                MessageDigest.getInstance("SHA-256").digest(Arrays.copyOf(bytes, bytes.length - 32)));
    }
    private static void record(String name, byte[] bytes, String outcome) throws Exception {
        if (System.nanoTime() - START > TIME_LIMIT_NANOS) throw new AssertionError("bounded corpus time limit exceeded");
        manifest.append("{\"case\":\"").append(name).append("\",\"bytes\":").append(bytes.length)
                .append(",\"sha256\":\"").append(hex(MessageDigest.getInstance("SHA-256").digest(bytes))).append("\",\"hash_basis\":\"raw-input\",\"result\":\"")
                .append(outcome).append("\"}\n");
    }
    private static String hex(byte[] bytes) {
        StringBuilder text = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) { int item = value & 255; if (item < 16) text.append('0'); text.append(Integer.toHexString(item)); }
        return text.toString();
    }
    private static void malformed(String name, byte[] bytes, String reason) throws Exception {
        check(checksumValid(bytes), "target must have correct SHA: " + name);
        Files.write(corpus.resolve(name + ".bin"), bytes);
        try {
            JournalCodec.decode(bytes); throw new AssertionError("accepted malformed checkpoint " + name);
        } catch (IOException expected) {
            if (reason != null) check(messages(expected).contains(reason), name + " wrong reason " + messages(expected));
            targeted++; rejected++; record(name, bytes, "EXPECTED_REJECT");
        }
    }
    private static String messages(Throwable problem) {
        StringBuilder text = new StringBuilder();
        while (problem != null) { text.append(problem.getClass().getSimpleName()).append(':').append(problem.getMessage()).append(' '); problem = problem.getCause(); }
        return text.toString();
    }
    private static Profile profile(String id, Map<String, ?> fields) { return Profile.of(id, 1, fields); }
    private static Map<String, Object> empty() { return new LinkedHashMap<String, Object>(); }
    private static void add(List<JournalCodec.Entry> entries, ActivationEngine engine, JournalCodec.Entry entry) {
        entry.apply(engine); entries.add(entry);
    }
    private static byte[] history(boolean reboot, boolean verify, boolean fail) throws Exception {
        List<JournalCodec.Entry> entries = new ArrayList<JournalCodec.Entry>(); ActivationEngine engine = new ActivationEngine();
        Profile target = profile("A", empty());
        add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.BEGIN, "a", 0, target, reboot, null));
        add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.START_APPLY, "a", 0, null, false, null));
        add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.APPLIED, "a", 0, null, false, null));
        if (verify || fail) add(entries, engine, new JournalCodec.Entry(fail ? JournalCodec.Action.VERIFY_FAILED : JournalCodec.Action.VERIFIED, "a", 1, null, false, "mismatch"));
        return JournalCodec.encode(entries, engine.effective().generation());
    }
    private static void arbitrary(String name, byte[] bytes) throws Exception {
        check(checksumValid(bytes), "fuzz checksum invalid");
        try {
            JournalCodec.Decoded decoded = JournalCodec.decode(bytes);
            byte[] normalized = JournalCodec.encode(decoded.entries, decoded.engine.effective().generation());
            JournalCodec.Decoded again = JournalCodec.decode(normalized);
            check(decoded.engine.effective().contentSha256().equals(again.engine.effective().contentSha256()), "roundtrip effective mismatch");
            check(decoded.engine.committed().contentSha256().equals(again.engine.committed().contentSha256()), "roundtrip committed mismatch");
            check(decoded.engine.effective().generation() == again.engine.effective().generation(), "roundtrip generation mismatch");
            check(Arrays.equals(normalized, JournalCodec.encode(again.entries, again.engine.effective().generation())), "encoding not at deterministic fixed point");
            accepted++; record(name, bytes, "ACCEPTED_VALIDATED_ROUNDTRIP");
        } catch (IOException rejectedInput) { rejected++; record(name, bytes, "REJECTED_IOEXCEPTION"); }
        catch (Throwable bug) { Files.write(corpus.resolve("UNEXPECTED-" + name + ".bin"), bytes); throw bug; }
    }
    private static Object randomValue(Random random, int depth) {
        int type = random.nextInt(depth == 0 ? 5 : 7);
        switch (type) {
            case 0: return null;
            case 1: return random.nextBoolean();
            case 2: return new BigDecimal(random.nextInt(20001) - 10000).movePointLeft(random.nextInt(5));
            case 3: return random.nextInt(1000);
            case 4: {
                StringBuilder text = new StringBuilder(); int length = random.nextInt(20);
                for (int index = 0; index < length; index++) text.append((char) random.nextInt(65536));
                return text.toString();
            }
            case 5: {
                List<Object> list = new ArrayList<Object>(); int size = random.nextInt(4);
                for (int i = 0; i < size; i++) list.add(randomValue(random, depth - 1));
                return list;
            }
            default: {
                Map<String, Object> object = empty(); int size = random.nextInt(4);
                for (int i = 0; i < size; i++) object.put("k" + i, randomValue(random, depth - 1));
                return object;
            }
        }
    }

    public static void main(String[] args) throws Exception {
        corpus = Paths.get(args[0]); Files.createDirectories(corpus);
        System.out.println("SEED hex=4f54495354584a31 decimal=" + SEED + " case_limit=600 time_limit_seconds=60 max_heap=256m");
        try {
            malformed("duplicate-map-key", beginValue(out -> { out.writeByte(5); out.writeInt(2); string(out, "x"); out.writeByte(0); string(out, "x"); out.writeByte(0); }), "duplicate key");
            for (int count : new int[] {-1, 65537, Integer.MAX_VALUE}) {
                malformed("object-count-" + Integer.toUnsignedString(count), beginValue(out -> { out.writeByte(5); out.writeInt(count); }), "collection size");
                malformed("array-count-" + Integer.toUnsignedString(count), oneField(out -> { out.writeByte(6); out.writeInt(count); }), "collection size");
            }
            byte[] empty = JournalCodec.encode(new ArrayList<JournalCodec.Entry>(), 0);
            malformed("negative-event-count", changed(empty, 24, -1), "event count");
            malformed("over-event-count", changed(empty, 24, JournalCodec.MAX_EVENTS + 1), "event count");
            malformed("declared-event-no-body", changed(empty, 24, 1), "EOFException");
            for (int length : new int[] {-1, 65537, Integer.MAX_VALUE}) {
                malformed("string-length-" + Integer.toUnsignedString(length), oneField(out -> { out.writeByte(3); out.writeInt(length); }), "string length");
            }
            malformed("odd-truncated-UTF16", oneField(out -> { out.writeByte(3); out.writeInt(1); out.writeByte(0); }), "string length");
            malformed("over-activation-id-length", changed(beginValue(out -> { out.writeByte(5); out.writeInt(0); }), 29, 129), "string length");
            for (String number : new String[] {"", "NaN", "Infinity", "+", "1e2147483648", "1e1001", "1e-1001"}) {
                malformed("number-invalid-" + targeted, oneField(out -> rawNumber(out, number)), null);
            }
            char[] digits = new char[1001]; Arrays.fill(digits, '7');
            malformed("number-precision-1001", oneField(out -> rawNumber(out, new String(digits))), "number exceeds");
            malformed("number-token-too-long", oneField(out -> { out.writeByte(4); out.writeInt(2101); }), "string length");
            malformed("depth-65", oneField(out -> { for (int i = 0; i < 65; i++) { out.writeByte(6); out.writeInt(1); } out.writeByte(0); }), "depth/nodes");
            malformed("node-limit", oneField(out -> { out.writeByte(6); out.writeInt(65535); for (int i = 0; i < 65535; i++) out.writeByte(0); }), "depth/nodes");
            malformed("numeric-expansion-budget", oneField(out -> { out.writeByte(6); out.writeInt(5000); for (int i = 0; i < 5000; i++) rawNumber(out, "1e1000"); }), "canonical expansion budget");
            malformed("unsupported-value-tag", oneField(out -> out.writeByte(255)), "unknown value tag");
            malformed("unknown-schema", changed(empty, 8, 3), "unknown schema version");
            malformed("version2-no-bound", changed(empty, 8, 2), "version 2 without bound action");
            malformed("bad-magic", changed(empty, 0, 0), "magic");
            malformed("bad-payload-length", changed(empty, 12, 0), "payload length");
            malformed("negative-generation", envelope(data(out -> { out.writeLong(-1); out.writeInt(0); }), 1), "negative generation");
            malformed("generation-replay-mismatch", envelope(data(out -> { out.writeLong(1); out.writeInt(0); }), 1), "generation/replay mismatch");
            malformed("unknown-action", envelope(data(out -> { out.writeLong(0); out.writeInt(1); out.writeByte(255); }), 1), "action");
            malformed("invalid-boolean", envelope(data(out -> { out.writeLong(0); out.writeInt(1); out.writeByte(1); string(out, "a"); out.writeLong(0); out.writeByte(2); }), 1), "boolean encoding");
            malformed("non-object-fields", beginValue(out -> { out.writeByte(6); out.writeInt(0); }), "fields must be an object");
            malformed("NONE-with-overrides", envelope(data(out -> { out.writeLong(0); out.writeInt(1); out.writeByte(1); string(out, "a"); out.writeLong(0); out.writeByte(0); out.writeByte(1); out.writeByte(5); out.writeInt(1); string(out, "x"); out.writeByte(0); }), 1), "NONE has fields");
            malformed("oversized-file", envelope(new byte[JournalCodec.MAX_FILE_BYTES - 47], 1), "file size");
            byte[] trailing = Arrays.copyOfRange(empty, 16, empty.length - 32 + 1);
            malformed("trailing-payload", envelope(trailing, 1), "trailing payload");

            for (int conflict = 0; conflict < 5; conflict++) {
                List<JournalCodec.Entry> entries = new ArrayList<JournalCodec.Entry>();
                Profile first = profile("A", empty());
                entries.add(new JournalCodec.Entry(JournalCodec.Action.BEGIN, "a", 0, first, false, null));
                Profile second = conflict == 0 ? profile("B", empty()) : conflict == 1 ? Profile.of("A", 2, empty()) : first;
                if (conflict == 4) { Map<String, Object> fields = empty(); fields.put("new", true); second = profile("A", fields); }
                entries.add(new JournalCodec.Entry(JournalCodec.Action.BEGIN, "a", conflict == 2 ? 1 : 0, second, conflict == 3, null));
                malformed("dedupe-conflict-" + conflict, JournalCodec.encode(entries, 0), "different request");
            }
            List<JournalCodec.Entry> stale = new ArrayList<JournalCodec.Entry>();
            stale.add(new JournalCodec.Entry(JournalCodec.Action.BEGIN, "a", 1, profile("A", empty()), false, null));
            malformed("stale-BEGIN", JournalCodec.encode(stale, 0), "generation changed");
            List<JournalCodec.Entry> premature = new ArrayList<JournalCodec.Entry>();
            premature.add(new JournalCodec.Entry(JournalCodec.Action.BEGIN, "a", 0, profile("A", empty()), false, null));
            premature.add(new JournalCodec.Entry(JournalCodec.Action.VERIFIED, "a", 0, null, false, null));
            malformed("premature-commit", JournalCodec.encode(premature, 0), "expected VERIFYING");
            List<JournalCodec.Entry> reboot = new ArrayList<JournalCodec.Entry>();
            reboot.add(new JournalCodec.Entry(JournalCodec.Action.BEGIN, "a", 0, profile("A", empty()), true, null));
            reboot.add(new JournalCodec.Entry(JournalCodec.Action.START_APPLY, "a", 0, null, false, null));
            reboot.add(new JournalCodec.Entry(JournalCodec.Action.APPLIED, "a", 0, null, false, null));
            reboot.add(new JournalCodec.Entry(JournalCodec.Action.VERIFIED, "a", 1, null, false, null));
            malformed("commit-skips-reboot", JournalCodec.encode(reboot, 1), "expected VERIFYING");

            JournalCodec.Decoded verifying = JournalCodec.decode(history(false, false, false));
            check(verifying.engine.committed().profile().isRealMode(), "decoder auto-committed VERIFYING");
            check("a".equals(verifying.inFlight), "VERIFYING not tracked");
            JournalCodec.Decoded failed = JournalCodec.decode(history(false, false, true));
            check(failed.engine.effective().generation() == 2 && failed.engine.committed().generation() == 0, "failure replay committed/rewound");
            check(failed.inFlight == null, "rolled-back replay still inflight");

            Random random = new Random(SEED);
            for (int index = 0; index < 128; index++) {
                List<JournalCodec.Entry> entries = new ArrayList<JournalCodec.Entry>(); ActivationEngine engine = new ActivationEngine();
                int transactions = 1 + random.nextInt(3);
                for (int transaction = 0; transaction < transactions; transaction++) {
                    String id = "case-" + index + "-tx-" + transaction; Map<String, Object> fields = empty();
                    fields.put("payload", randomValue(random, 4));
                    Profile target = random.nextInt(5) == 0 ? Profile.realMode() : Profile.of(id, 1 + random.nextInt(10), fields);
                    boolean needsReboot = random.nextBoolean(); long generation = engine.effective().generation();
                    add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.BEGIN, id, generation, target, needsReboot, null));
                    add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.START_APPLY, id, generation, null, false, null));
                    add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.APPLIED, id, generation, null, false, null));
                    if (needsReboot) add(entries, engine, new JournalCodec.Entry(JournalCodec.Action.REBOOT_OBSERVED, id, generation + 1, null, false, null));
                    add(entries, engine, new JournalCodec.Entry(random.nextBoolean() ? JournalCodec.Action.VERIFIED : JournalCodec.Action.VERIFY_FAILED, id, generation + 1, null, false, "seeded mismatch"));
                }
                byte[] bytes = JournalCodec.encode(entries, engine.effective().generation());
                JournalCodec.Decoded decoded = JournalCodec.decode(bytes);
                check(Arrays.equals(bytes, JournalCodec.encode(decoded.entries, decoded.engine.effective().generation())), "valid generated byte roundtrip");
                check(decoded.engine.effective().contentSha256().equals(engine.effective().contentSha256()), "generated effective mismatch");
                generated++; arbitrary("generated-" + index, bytes);
            }
            byte[] baseline = history(false, true, false);
            for (int index = 0; index < 256; index++) {
                byte[] bytes = baseline.clone(); int flips = 1 + random.nextInt(3);
                for (int flip = 0; flip < flips; flip++) bytes[random.nextInt(bytes.length - 32)] ^= (byte) (1 + random.nextInt(255));
                rehash(bytes); mutated++; arbitrary("mutation-" + index, bytes);
            }
            for (int index = 0; index < 64; index++) {
                byte[] payload = new byte[12 + random.nextInt(245)]; random.nextBytes(payload);
                randomPayloads++; arbitrary("random-payload-" + index, envelope(payload, 1));
            }
            byte[] body = Arrays.copyOfRange(baseline, 16, baseline.length - 32);
            for (int index = 0; index < 32; index++) {
                int length = index * body.length / 32;
                byte[] bytes = envelope(Arrays.copyOf(body, length), 1);
                check(checksumValid(bytes), "inner truncation SHA");
                try { JournalCodec.decode(bytes); throw new AssertionError("accepted inner truncation " + length); }
                catch (IOException expected) { innerTruncations++; rejected++; record("inner-truncated-" + index, bytes, "EXPECTED_REJECT"); }
            }
            int total = targeted + generated + mutated + randomPayloads + innerTruncations;
            check(total <= 600, "case count unbounded");
            System.out.println("CORPUS targeted=" + targeted + " generated=" + generated + " mutated=" + mutated + " random_payloads=" + randomPayloads + " inner_truncations=" + innerTruncations + " accepted=" + accepted + " rejected=" + rejected);
            System.out.println("RESULT fuzz_cases=" + total + " assertions=" + assertions + " failures=0 elapsed_ms=" + ((System.nanoTime() - START) / 1000000L) + " device=NOT_RUN");
        } finally {
            Files.write(corpus.resolve("cases.jsonl"), manifest.toString().getBytes(StandardCharsets.UTF_8));
        }
    }
}
