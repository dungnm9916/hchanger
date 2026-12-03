package android.util;

import android.os.Process;
import java.util.Properties;
import sun.nio.fs.HChangerSnapshot;

/** Explicit application-only virtual operator. Does not change modem state. */
public final class HChangerTelephony {
    private static String value(String key) {
        try {
            int uid = Process.myUid();
            if (uid % 100000 < 10000) return null;
            Properties config = HChangerSnapshot.current().runtime();
            return select(key, uid, config);
        } catch (Exception | LinkageError failure) { return null; }
    }

    public static String select(String key, int uid, Properties config) {
        if (uid % 100000 < 10000 || !"1".equals(config.getProperty("schema")) ||
                !"virtual".equals(config.getProperty("sim.mode")) ||
                !config.getProperty("generation", "").matches("[0-9a-f]{64}")) return null;
        String numeric = config.getProperty("operator.numeric", "");
        String name = config.getProperty("operator.name", "");
        if (!numeric.matches("[0-9]{5,6}") || name.length() == 0 || name.length() > 128) return null;
        if ("operator.numeric".equals(key)) return numeric;
        if ("operator.name".equals(key)) return name;
        // Optional SIM identity fields — absent when profile was generated before HChanger
        // added SIM spoofing; present once ids block includes iccid/imsi/phone.
        if ("sim.iccid".equals(key)) {
            String v = config.getProperty("sim.iccid", "");
            return v.matches("89[0-9]{16,18}") ? v : null;
        }
        if ("sim.imsi".equals(key)) {
            String v = config.getProperty("sim.imsi", "");
            return v.matches("[0-9]{15}") ? v : null;
        }
        if ("sim.phone".equals(key)) {
            String v = config.getProperty("sim.phone", "");
            return v.matches("\\+[1-9][0-9]{6,14}") ? v : null;
        }
        return null;
    }

    public static String numeric() { return value("operator.numeric"); }
    public static String name()    { return value("operator.name"); }
    public static String iccid()   { return value("sim.iccid"); }
    public static String imsi()    { return value("sim.imsi"); }
    public static String phone()   { return value("sim.phone"); }
}
