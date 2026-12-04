package android.util;

import android.os.Process;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.List;
import java.util.Properties;
import sun.nio.fs.HChangerSnapshot;

/** Explicit application-only camera characteristics.
 *
 * The ROM's Camera2 path calls {@link #scan()} for app UIDs and fills
 * CameraCharacteristics from the returned entries; this helper holds no
 * android.hardware.camera2 dependency so it stays host-testable.
 *
 * Runtime config carries the set as one scalar under {@code camera.list}:
 *   entry := idB64 "," facing "," pixelW "," pixelH "," physWmm "," physHmm ","
 *            focalMm "," apertureF "," isoMin "," isoMax "," sizesB64
 *   list  := entry (";" entry)*        (1..8 entries)
 * id/sizes are Base64 of UTF-8; facing is 0 (front) or 1 (back); pixel/iso are
 * integers; physical/focal/aperture are decimals. All values are hardware ground
 * truth supplied by the caller for the model being presented, never invented.
 */
public final class HChangerCamera {
    public static final int MAX_ENTRIES = 8;
    private static final String DECIMAL = "[0-9]{1,6}(?:\\.[0-9]{1,4})?";

    /** One camera descriptor. Immutable; already validated. */
    public static final class Entry {
        public final String id, supportedSizes;
        public final int facing, pixelWidth, pixelHeight, isoMin, isoMax;
        public final float physicalWidthMm, physicalHeightMm, focalLengthMm, apertureF;
        Entry(String id, int facing, int pixelWidth, int pixelHeight, float physicalWidthMm,
              float physicalHeightMm, float focalLengthMm, float apertureF, int isoMin, int isoMax,
              String supportedSizes) {
            this.id = id; this.facing = facing; this.pixelWidth = pixelWidth;
            this.pixelHeight = pixelHeight; this.physicalWidthMm = physicalWidthMm;
            this.physicalHeightMm = physicalHeightMm; this.focalLengthMm = focalLengthMm;
            this.apertureF = apertureF; this.isoMin = isoMin; this.isoMax = isoMax;
            this.supportedSizes = supportedSizes;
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
                !"true".equals(config.getProperty("camera.enabled")) ||
                !config.getProperty("generation", "").matches("[0-9a-f]{64}")) return null;
        String raw = config.getProperty("camera.list");
        if (raw == null || raw.isEmpty()) return null;
        String[] parts = raw.split(";", -1);
        if (parts.length < 1 || parts.length > MAX_ENTRIES) return null;
        List<Entry> out = new ArrayList<Entry>(parts.length);
        try {
            for (String part : parts) {
                String[] f = part.split(",", -1);
                if (f.length != 11) return null;
                String id = utf8(Base64.getDecoder().decode(f[0]));
                if (id.isEmpty() || id.length() > 16) return null;
                if (!f[1].equals("0") && !f[1].equals("1")) return null;             // LENS_FACING
                if (!f[2].matches("[0-9]{1,6}") || !f[3].matches("[0-9]{1,6}")) return null;
                for (int i = 4; i <= 7; i++) if (!f[i].matches(DECIMAL)) return null; // phys W/H, focal, aperture
                if (!f[8].matches("[0-9]{1,7}") || !f[9].matches("[0-9]{1,7}")) return null; // ISO min/max
                int isoMin = Integer.parseInt(f[8]), isoMax = Integer.parseInt(f[9]);
                if (isoMin < 1 || isoMax < isoMin) return null;
                String sizes = utf8(Base64.getDecoder().decode(f[10]));
                if (sizes.isEmpty() || sizes.length() > 2048 ||
                        !sizes.matches("[0-9]{1,6}x[0-9]{1,6}(?:,[0-9]{1,6}x[0-9]{1,6})*")) return null;
                out.add(new Entry(id, Integer.parseInt(f[1]), Integer.parseInt(f[2]),
                        Integer.parseInt(f[3]), Float.parseFloat(f[4]), Float.parseFloat(f[5]),
                        Float.parseFloat(f[6]), Float.parseFloat(f[7]), isoMin, isoMax, sizes));
            }
        } catch (IllegalArgumentException malformed) { return null; }
        return Collections.unmodifiableList(out);
    }

    /** Adapter for the ROM hook: returns camera id String[] or null to fall through. */
    public static String[] getCameraIds() {
        List<Entry> entries = scan();
        if (entries == null) return null;
        String[] ids = new String[entries.size()];
        for (int i = 0; i < ids.length; i++) ids[i] = entries.get(i).id;
        return ids;
    }

    private static String utf8(byte[] bytes) {
        return new String(bytes, java.nio.charset.StandardCharsets.UTF_8);
    }

    private HChangerCamera() {}
}
