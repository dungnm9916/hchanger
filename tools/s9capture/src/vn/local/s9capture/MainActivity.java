package vn.local.s9capture;

import android.app.Activity;
import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorManager;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.graphics.ImageFormat;
import android.os.Bundle;
import android.util.Base64;
import android.util.Log;
import android.util.Range;
import android.util.Size;
import android.util.SizeF;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.File;
import java.io.FileOutputStream;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.List;

/** Read-only capture/verify helper for the S9 thermal/sensor/camera spoof.
 *
 * Run with the projection OFF to capture real ground truth; run with it ON to
 * verify the spoofed values. It never writes to the system; it only queries the
 * public SensorManager / CameraManager APIs and probes the thermal sysfs paths.
 * Output goes to logcat (tag S9CAP), the on-screen text view, and a file under the
 * app's external files dir. The sensor.list / camera.list lines are ready to paste
 * into an s9tool profile. Encoding matches android.util.HChangerSensor/HChangerCamera
 * (standard Base64 with padding for the string sub-fields). */
public final class MainActivity extends Activity {
    private static final String TAG = "S9CAP";
    private final StringBuilder report = new StringBuilder();

    private void line(String s) { report.append(s).append('\n'); Log.i(TAG, s); }

    private static String b64(String s) {
        return Base64.encodeToString(s.getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP);
    }

    /** Shortest round-trip decimal with no exponent, matching the consumers' DECIMAL regex. */
    private static String dec(float v) {
        if (Float.isNaN(v) || Float.isInfinite(v)) return "0";
        return new BigDecimal(Float.toString(v)).toPlainString();
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        try { captureSensors(); } catch (Throwable t) { line("SENSOR ERROR: " + t); }
        try { captureCameras(); } catch (Throwable t) { line("CAMERA ERROR: " + t); }
        try { probeThermal(); } catch (Throwable t) { line("THERMAL ERROR: " + t); }
        try { probeBattery(); } catch (Throwable t) { line("BATTERY ERROR: " + t); }
        try {
            File out = new File(getExternalFilesDir(null), "s9-capture.txt");
            FileOutputStream fos = new FileOutputStream(out);
            fos.write(report.toString().getBytes(StandardCharsets.UTF_8));
            fos.close();
            Log.i(TAG, "WROTE " + out.getAbsolutePath());
        } catch (Throwable t) { Log.e(TAG, "write failed", t); }

        TextView tv = new TextView(this);
        tv.setTextSize(9f);
        tv.setText(report.toString());
        ScrollView sv = new ScrollView(this);
        sv.addView(tv);
        setContentView(sv);
    }

    private void captureSensors() {
        SensorManager sm = (SensorManager) getSystemService(Context.SENSOR_SERVICE);
        List<Sensor> sensors = sm.getSensorList(Sensor.TYPE_ALL);
        line("=== SENSORS (" + sensors.size() + ") ===");
        StringBuilder list = new StringBuilder();
        for (int i = 0; i < sensors.size(); i++) {
            Sensor s = sensors.get(i);
            // sensor.list field order: nameB64,vendorB64,type,version,maxRange,resolution,power,minDelay
            String entry = b64(s.getName()) + "," + b64(s.getVendor()) + "," + s.getType() + ","
                    + s.getVersion() + "," + dec(s.getMaximumRange()) + "," + dec(s.getResolution())
                    + "," + dec(s.getPower()) + "," + s.getMinDelay();
            if (i > 0) list.append(';');
            list.append(entry);
            line("  [" + i + "] " + s.getName() + " | " + s.getVendor() + " | type=" + s.getType()
                    + " ver=" + s.getVersion() + " maxRange=" + s.getMaximumRange()
                    + " resolution=" + s.getResolution() + " power=" + s.getPower()
                    + " minDelay=" + s.getMinDelay());
        }
        line("");
        line("sensor.list=" + list);
        line("");
    }

    private void captureCameras() throws Exception {
        CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
        String[] ids = cm.getCameraIdList();
        line("=== CAMERAS (" + ids.length + ") ===");
        StringBuilder list = new StringBuilder();
        boolean first = true;
        for (String id : ids) {
            CameraCharacteristics c = cm.getCameraCharacteristics(id);
            Integer facing = c.get(CameraCharacteristics.LENS_FACING);          // FRONT=0, BACK=1, EXTERNAL=2
            Size pixel = c.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE);
            SizeF phys = c.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE);
            float[] focal = c.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS);
            float[] aperture = c.get(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES);
            Range<Integer> iso = c.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE);
            StreamConfigurationMap map = c.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            StringBuilder sizes = new StringBuilder();
            if (map != null) {
                Size[] outs = map.getOutputSizes(ImageFormat.JPEG);
                if (outs != null) for (int j = 0; j < outs.length; j++) {
                    if (j > 0) sizes.append(',');
                    sizes.append(outs[j].getWidth()).append('x').append(outs[j].getHeight());
                }
            }
            String human = "  id=" + id + " facing=" + facing + " pixel=" + pixel + " physMm=" + phys
                    + " focal=" + (focal != null && focal.length > 0 ? focal[0] : "?")
                    + " aperture=" + (aperture != null && aperture.length > 0 ? aperture[0] : "?")
                    + " iso=" + iso + " jpegSizes=" + sizes;
            line(human);
            if (facing == null || pixel == null || phys == null || focal == null || focal.length == 0
                    || aperture == null || aperture.length == 0 || iso == null || sizes.length() == 0) {
                line("  (skipped camera.list entry for id=" + id + ": a characteristic was null)");
                continue;
            }
            // camera.list field order:
            // idB64,facing,pixelW,pixelH,physWmm,physHmm,focalMm,apertureF,isoMin,isoMax,sizesB64
            String entry = b64(id) + "," + facing + "," + pixel.getWidth() + "," + pixel.getHeight()
                    + "," + dec(phys.getWidth()) + "," + dec(phys.getHeight()) + "," + dec(focal[0])
                    + "," + dec(aperture[0]) + "," + iso.getLower() + "," + iso.getUpper()
                    + "," + b64(sizes.toString());
            if (!first) list.append(';');
            list.append(entry);
            first = false;
        }
        line("");
        line("camera.list=" + list);
        line("");
    }

    private void probeThermal() {
        line("=== THERMAL sysfs probe (/sys/class/thermal) ===");
        line("(Readable only if the projection is active or the app is privileged; untrusted apps are normally SELinux-denied.)");
        int found = 0;
        for (int i = 0; i < 64; i++) {
            String type = readFile("/sys/class/thermal/thermal_zone" + i + "/type");
            String temp = readFile("/sys/class/thermal/thermal_zone" + i + "/temp");
            if (type == null && temp == null) continue;
            found++;
            line("  thermal_zone" + i + ": type=" + type + " temp=" + temp);
        }
        if (found == 0) line("  no thermal_zone readable by this app");
    }

    private void probeBattery() {
        line("=== BATTERY sysfs probe (/sys/class/power_supply/battery) ===");
        line("(fis = FileInputStream, raf = RandomAccessFile, nio = Files.readAllBytes; null = unreadable for this app.)");
        for (String leaf : new String[] {"cycle_count", "temp", "voltage_now", "charge_full_design"}) {
            String path = "/sys/class/power_supply/battery/" + leaf;
            line("  " + leaf + ": fis=" + readFile(path) + " raf=" + readRandom(path) + " nio=" + readNio(path));
        }
    }

    /** java.nio.file path (API 26+): reaches UnixNativeDispatcher.open, the third core-oj hook. */
    private static String readNio(String path) {
        try {
            byte[] data = java.nio.file.Files.readAllBytes(java.nio.file.Paths.get(path));
            return new String(data, StandardCharsets.UTF_8).trim();
        } catch (Throwable t) {
            return null;
        }
    }

    private static String readRandom(String path) {
        try {
            byte[] buf = new byte[256];
            java.io.RandomAccessFile in = new java.io.RandomAccessFile(path, "r");
            int n = in.read(buf);
            in.close();
            if (n <= 0) return "";
            return new String(buf, 0, n, StandardCharsets.UTF_8).trim();
        } catch (Throwable t) {
            return null;
        }
    }

    private static String readFile(String path) {
        try {
            byte[] buf = new byte[256];
            java.io.FileInputStream in = new java.io.FileInputStream(path);
            int n = in.read(buf);
            in.close();
            if (n <= 0) return "";
            return new String(buf, 0, n, StandardCharsets.UTF_8).trim();
        } catch (Throwable t) {
            return null;
        }
    }
}
