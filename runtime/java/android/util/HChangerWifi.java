package android.util;

import android.net.wifi.ScanResult;
import android.os.Process;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.List;
import java.util.Properties;
import sun.nio.fs.HChangerSnapshot;

/** Explicit application-only Wi-Fi scan fingerprint.
 *
 * The ROM's WifiService calls {@link #scan()} for app UIDs and builds ScanResult
 * objects from the returned entries; this helper never touches the radio and
 * holds no android.net.wifi dependency so it stays host-testable.
 *
 * Runtime config carries the list as a single scalar under {@code wifi.scanList}:
 *   entry := bssid "," level "," freq "," ssidBase64 "," capabilitiesBase64
 *   list  := entry (";" entry)*        (1..8 entries)
 * bssid is uppercase XX:XX:XX:XX:XX:XX, level a negative dBm int, freq a positive
 * int; ssid/capabilities are Base64 (standard, no newlines) of UTF-8 bytes.
 */
public final class HChangerWifi {
    public static final int MAX_ENTRIES = 8;

    /** One scan entry. Immutable; fields decoded and already validated. */
    public static final class Entry {
        public final String bssid, ssid, capabilities;
        public final int level, frequency;
        Entry(String bssid, String ssid, int level, int frequency, String capabilities) {
            this.bssid = bssid; this.ssid = ssid; this.level = level;
            this.frequency = frequency; this.capabilities = capabilities;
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
                !"true".equals(config.getProperty("wifi.enabled")) ||
                !config.getProperty("generation", "").matches("[0-9a-f]{64}")) return null;
        String raw = config.getProperty("wifi.scanList");
        if (raw == null || raw.isEmpty()) return null;
        String[] parts = raw.split(";", -1);
        if (parts.length < 1 || parts.length > MAX_ENTRIES) return null;
        List<Entry> out = new ArrayList<Entry>(parts.length);
        try {
            for (String part : parts) {
                String[] field = part.split(",", -1);
                if (field.length != 5) return null;
                String bssid = field[0];
                if (!bssid.matches("[0-9A-F]{2}(?::[0-9A-F]{2}){5}")) return null;
                if (!field[1].matches("-?[0-9]{1,4}") || !field[2].matches("[0-9]{1,6}")) return null;
                int level = Integer.parseInt(field[1]);
                int frequency = Integer.parseInt(field[2]);
                if (level > 0 || level < -120 || frequency < 1000 || frequency > 7200) return null;
                String ssid = utf8(Base64.getDecoder().decode(field[3]));
                String capabilities = utf8(Base64.getDecoder().decode(field[4]));
                if (ssid.length() > 32 || capabilities.length() > 256) return null;
                out.add(new Entry(bssid, ssid, level, frequency, capabilities));
            }
        } catch (IllegalArgumentException malformed) { return null; }
        return Collections.unmodifiableList(out);
    }

    /** Adapter for the ROM hook: returns a List&lt;ScanResult&gt; or null to fall through. */
    public static List<ScanResult> getScanResults() {
        List<Entry> entries = scan();
        if (entries == null) return null;
        List<ScanResult> results = new ArrayList<ScanResult>(entries.size());
        for (Entry e : entries) {
            ScanResult r = new ScanResult();
            r.SSID = e.ssid;
            r.BSSID = e.bssid;
            r.capabilities = e.capabilities;
            r.level = e.level;
            r.frequency = e.frequency;
            results.add(r);
        }
        return Collections.unmodifiableList(results);
    }

    private static String utf8(byte[] bytes) {
        return new String(bytes, java.nio.charset.StandardCharsets.UTF_8);
    }

    private HChangerWifi() {}
}
