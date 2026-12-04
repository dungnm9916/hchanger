package android.util;

import android.os.Process;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.List;
import java.util.Properties;
import sun.nio.fs.HChangerSnapshot;

/** Explicit application-only sensor roster.
 *
 * The ROM's SensorManager path calls {@link #scan()} for app UIDs and builds
 * android.hardware.Sensor objects from the returned entries; this helper holds no
 * android.hardware dependency so it stays host-testable, exactly like HChangerWifi.
 *
 * Runtime config carries the roster as one scalar under {@code sensor.list}:
 *   entry := nameB64 "," vendorB64 "," type "," version "," maxRange ","
 *            resolution "," power "," minDelay
 *   list  := entry (";" entry)*        (1..64 entries)
 * name/vendor are Base64 (standard) of UTF-8 bytes; type/version/minDelay are
 * integers; maxRange/resolution/power are decimals. Values are hardware ground
 * truth supplied by the caller (captured from the real device), never invented.
 */
public final class HChangerSensor {
    public static final int MAX_ENTRIES = 64;
    // Real Android sensor values span a wide range: step-counter maxRange is ~2^32
    // (10 integer digits) and some resolutions are ~6e-8 (15+ fractional digits after
    // BigDecimal.toPlainString). Bounds are generous but finite so parsing stays safe.
    private static final String DECIMAL = "-?[0-9]{1,12}(?:\\.[0-9]{1,20})?";

    /** One sensor descriptor. Immutable; already validated. */
    public static final class Entry {
        public final String name, vendor;
        public final int type, version, minDelay;
        public final float maxRange, resolution, power;
        Entry(String name, String vendor, int type, int version,
              float maxRange, float resolution, float power, int minDelay) {
            this.name = name; this.vendor = vendor; this.type = type; this.version = version;
            this.maxRange = maxRange; this.resolution = resolution; this.power = power;
            this.minDelay = minDelay;
        }
    }

    public static List<Entry> scan() {
        try {
            int uid = Process.myUid();
            if (uid % 100000 < 10000) return null;
            return select(uid, HChangerSnapshot.current().runtime());
        } catch (Exception | LinkageError failure) { return null; }
    }

    public static List<Entry> select(int uid, Properties config) {
        if (uid % 100000 < 10000 || !"1".equals(config.getProperty("schema")) ||
                !"true".equals(config.getProperty("sensor.enabled")) ||
                !config.getProperty("generation", "").matches("[0-9a-f]{64}")) return null;
        String raw = config.getProperty("sensor.list");
        if (raw == null || raw.isEmpty()) return null;
        String[] parts = raw.split(";", -1);
        if (parts.length < 1 || parts.length > MAX_ENTRIES) return null;
        List<Entry> out = new ArrayList<Entry>(parts.length);
        try {
            for (String part : parts) {
                String[] f = part.split(",", -1);
                if (f.length != 8) return null;
                String name = utf8(Base64.getDecoder().decode(f[0]));
                String vendor = utf8(Base64.getDecoder().decode(f[1]));
                if (name.isEmpty() || name.length() > 64 || vendor.isEmpty() || vendor.length() > 64) return null;
                if (!f[2].matches("[0-9]{1,5}") || !f[3].matches("[0-9]{1,6}")) return null;
                for (int i = 4; i <= 6; i++) if (!f[i].matches(DECIMAL)) return null;
                if (!f[7].matches("-?[0-9]{1,9}")) return null;
                out.add(new Entry(name, vendor, Integer.parseInt(f[2]), Integer.parseInt(f[3]),
                        Float.parseFloat(f[4]), Float.parseFloat(f[5]), Float.parseFloat(f[6]),
                        Integer.parseInt(f[7])));
            }
        } catch (IllegalArgumentException malformed) { return null; }
        return Collections.unmodifiableList(out);
    }

    /**
     * Adapter for the ROM hook: returns a List&lt;Sensor&gt; or null to fall through.
     * Uses reflection because android.hardware.Sensor has a package-private constructor.
     * Field names confirmed from device classes.dex (unchanged from AOSP Android 10).
     */
    @SuppressWarnings("unchecked")
    public static List getSensorList() {
        List<Entry> entries = scan();
        if (entries == null) return null;
        try {
            Class<?> cls = Class.forName("android.hardware.Sensor");
            java.lang.reflect.Constructor<?> ctor = cls.getDeclaredConstructor();
            ctor.setAccessible(true);
            List<Object> sensors = new ArrayList<Object>(entries.size());
            for (Entry e : entries) {
                Object s = ctor.newInstance();
                setField(cls, s, "mName",       e.name);
                setField(cls, s, "mVendor",     e.vendor);
                setField(cls, s, "mType",       e.type);
                setField(cls, s, "mVersion",    e.version);
                setField(cls, s, "mMaxRange",   e.maxRange);
                setField(cls, s, "mResolution", e.resolution);
                setField(cls, s, "mPower",      e.power);
                setField(cls, s, "mMinDelay",   e.minDelay);
                sensors.add(s);
            }
            return Collections.unmodifiableList(sensors);
        } catch (Exception | LinkageError failure) { return null; }
    }

    private static void setField(Class<?> cls, Object obj, String name, Object value) throws Exception {
        java.lang.reflect.Field f = cls.getDeclaredField(name);
        f.setAccessible(true);
        f.set(obj, value);
    }

    private static String utf8(byte[] bytes) {
        return new String(bytes, java.nio.charset.StandardCharsets.UTF_8);
    }

    private HChangerSensor() {}
}
