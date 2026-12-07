package sun.nio.fs;

import android.os.Process;
import java.io.File;
import java.util.Properties;

/** Read-only application views. Never redirects writes or system processes. */
public final class HChangerNio {
    private static final String ROOT = "/system/etc/HChangerRuntime/";

    public static UnixPath redirect(UnixPath path, int flags) {
        String replacement = redirectName(path.toString(), flags);
        return replacement == null ? path : (UnixPath)(Object)path.getFileSystem().getPath(replacement, new String[0]);
    }

    public static File redirectFile(File file) {
        if (file == null) return null;
        String replacement = redirectName(file.getPath(), 0);
        return replacement == null ? file : new File(replacement);
    }

    public static File redirectRandomFile(File file, String mode) {
        return "r".equals(mode) ? redirectFile(file) : file;
    }

    // java.nio path: Android's Files.* opens through UnixNativeDispatcher.openat
    // (openatSupported()==true), which carries the path as raw bytes with no
    // trailing NUL (NativeBuffers.asNativeBuffer appends it). Matched targets are
    // pure ASCII, so UTF-8 round-trips exactly; any other input returns the
    // original array unchanged, so non-matching opens are never disturbed.
    public static byte[] redirectAt(byte[] path, int flags) {
        if (path == null) return path;
        try {
            String replacement = redirectName(new String(path, "UTF-8"), flags);
            return replacement == null ? path : replacement.getBytes("UTF-8");
        } catch (Exception | LinkageError failure) {
            return path;
        }
    }

    private static String redirectName(String name, int flags) {
        // O_ACCMODE, O_CREAT, O_EXCL, O_TRUNC, O_APPEND, O_DIRECTORY, O_PATH.
        if ((flags & (3 | 64 | 128 | 512 | 1024 | 65536 | 2097152)) != 0) return null;
        String leaf = leaf(name);
        if (leaf == null && batteryLeaf(name) == null && thermalLeaf(name) == null) return null;
        try {
            int uid = Process.myUid();
            if (uid % 100000 < 10000) return null;
            Properties config = HChangerSnapshot.current().runtime();
            leaf = select(name, flags, uid, config);
            if (leaf == null) return null;
            File replacement = new File(ROOT + leaf);
            if (!replacement.isFile()) return null;
            return replacement.getPath();
        } catch (Exception | LinkageError failure) {
            return null;
        }
    }

    public static String select(String name, int flags, int uid, Properties config) {
        if ((flags & (3 | 64 | 128 | 512 | 1024 | 65536 | 2097152)) != 0 || uid % 100000 < 10000) return null;
        if (!"1".equals(config.getProperty("schema")) ||
                !config.getProperty("generation", "").matches("[0-9a-f]{64}")) return null;
        // Battery sysfs is gated on its own flag, independent of CPU projection.
        String battery = batteryLeaf(name);
        if (battery != null) return "true".equals(config.getProperty("battery.enabled")) ? battery : null;
        // Thermal zones gated on their own flag + projected zone count.
        String thermal = thermalLeaf(name);
        if (thermal != null) {
            if (!"true".equals(config.getProperty("thermal.enabled"))) return null;
            try {
                int zones = Integer.parseInt(config.getProperty("thermal.zoneCount", "0"));
                int index = Integer.parseInt(thermal.substring(8, thermal.lastIndexOf('-')));
                return (zones >= 1 && zones <= 64 && index < zones) ? thermal : null;
            } catch (NumberFormatException failure) { return null; }
        }
        String leaf = leaf(name);
        if (leaf == null || !"true".equals(config.getProperty("cpu.enabled"))) return null;
        try {
            int cores = Integer.parseInt(config.getProperty("cpu.coreCount", "0"));
            if (cores < 1 || cores > 32) return null;
            if (leaf.startsWith("cpu") && leaf.endsWith("-maxfreq") &&
                    Integer.parseInt(leaf.substring(3, leaf.length()-8)) >= cores) return null;
            return leaf;
        } catch (NumberFormatException failure) { return null; }
    }

    public static String batteryLeaf(String name) {
        if ("/sys/class/power_supply/battery/cycle_count".equals(name)) return "battery-cycle_count";
        if ("/sys/class/power_supply/battery/temp".equals(name)) return "battery-temp";
        if ("/sys/class/power_supply/battery/voltage_now".equals(name)) return "battery-voltage_now";
        if ("/sys/class/power_supply/battery/charge_full_design".equals(name)) return "battery-charge_full_design";
        return null;
    }

    public static String thermalLeaf(String name) {
        String prefix = "/sys/class/thermal/thermal_zone";
        if (!name.startsWith(prefix)) return null;
        String rest = name.substring(prefix.length());  // "{i}/type" or "{i}/temp"
        int slash = rest.indexOf('/');
        if (slash < 1) return null;
        String core = rest.substring(0, slash);
        String file = rest.substring(slash + 1);
        if (!core.matches("0|[1-9][0-9]?")) return null;
        int index = Integer.parseInt(core);
        if (index >= 64) return null;
        if (file.equals("type")) return "thermal-" + index + "-type";
        if (file.equals("temp")) return "thermal-" + index + "-temp";
        return null;
    }

    public static String leaf(String name) {
        if ("/proc/cpuinfo".equals(name)) return "cpuinfo";
        if ("/sys/devices/system/cpu/possible".equals(name)) return "possible";
        if ("/sys/devices/system/cpu/present".equals(name)) return "present";
        String prefix = "/sys/devices/system/cpu/cpu";
        String suffix = "/cpufreq/cpuinfo_max_freq";
        if (!name.startsWith(prefix) || !name.endsWith(suffix)) return null;
        String core = name.substring(prefix.length(), name.length() - suffix.length());
        if (!core.matches("0|[1-9][0-9]?")) return null;
        int index = Integer.parseInt(core);
        return index < 32 ? "cpu" + index + "-maxfreq" : null;
    }
}
