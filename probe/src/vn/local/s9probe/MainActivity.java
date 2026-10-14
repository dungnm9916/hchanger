package vn.local.s9probe;

import android.app.Activity;
import android.app.ActivityManager;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.SystemClock;
import android.system.Os;
import android.system.StructUtsname;
import android.location.Location;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.graphics.Point;
import android.util.DisplayMetrics;
import android.widget.TextView;
import android.widget.ScrollView;
import android.graphics.Color;
import android.opengl.EGL14;
import android.opengl.EGLDisplay;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLSurface;
import android.opengl.GLES20;
import android.telephony.TelephonyManager;
import org.json.JSONObject;
import org.json.JSONArray;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/** Local, debuggable QA probe. No network, telephony, location permissions. */
public class MainActivity extends Activity implements SensorEventListener {
    private final JSONObject report = new JSONObject();
    private final JSONArray events = new JSONArray();
    private SensorManager sensors;
    private TextView text;
    private void put(String k, Object v) { try { report.put(k,v); } catch(Exception ignored){} }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        text = new TextView(this); text.setTextSize(17); text.setTextColor(Color.rgb(238,235,244)); text.setPadding(30,36,30,36);
        ScrollView scroll=new ScrollView(this); scroll.setBackgroundColor(Color.rgb(25,25,31)); scroll.addView(text); setContentView(scroll);
        text.setText("HChanger · Kiểm tra thông tin\n\nĐang đọc dữ liệu thiết bị…");
        put("schema",1); put("capturedMillis",System.currentTimeMillis());
        JSONObject build = new JSONObject();
        try {
            build.put("brand",Build.BRAND); build.put("manufacturer",Build.MANUFACTURER);
            build.put("model",Build.MODEL); build.put("device",Build.DEVICE); build.put("product",Build.PRODUCT);
            build.put("board",Build.BOARD); build.put("hardware",Build.HARDWARE); build.put("fingerprint",Build.FINGERPRINT);
            build.put("release",Build.VERSION.RELEASE); build.put("api",Build.VERSION.SDK_INT);
            put("build",build);
            put("runtimeAvailableProcessors",Runtime.getRuntime().availableProcessors());
            put("uidProcess",android.os.Process.myUid()); put("uidOs",Os.getuid());
            StructUtsname uname = Os.uname(); put("kernelRelease",uname.release); put("kernelVersion",uname.version);
            put("osVersion",System.getProperty("os.version")); put("elapsedRealtime",SystemClock.elapsedRealtime());
            ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
            ((ActivityManager)getSystemService(ACTIVITY_SERVICE)).getMemoryInfo(memory);
            put("memoryTotal",memory.totalMem); put("memoryAvailable",memory.availMem);
            Point size = new Point(); getWindowManager().getDefaultDisplay().getRealSize(size);
            put("width",size.x); put("height",size.y);
            DisplayMetrics metrics = new DisplayMetrics(); getWindowManager().getDefaultDisplay().getRealMetrics(metrics);
            put("dpi",metrics.densityDpi);
            Location loc = new Location("s9tool-controlled-input"); loc.setLatitude(10.123456); loc.setLongitude(20.654321);
            put("latitude",loc.getLatitude()); put("longitude",loc.getLongitude());
            put("locationMeaning","Controlled Location getter test, not a GPS fix");
            put("firstInstallTime",getPackageManager().getPackageInfo(getPackageName(),0).firstInstallTime);
            put("lastUpdateTime",getPackageManager().getPackageInfo(getPackageName(),0).lastUpdateTime);
        } catch(Exception e) {put("apiError",e.toString());}
        try {
            EGLDisplay display=EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
            if(!EGL14.eglInitialize(display,new int[2],0,new int[2],0))throw new Exception("eglInitialize");
            EGLConfig[] configs=new EGLConfig[1];int[] count=new int[1];
            EGL14.eglChooseConfig(display,new int[]{EGL14.EGL_RENDERABLE_TYPE,EGL14.EGL_OPENGL_ES2_BIT,
                EGL14.EGL_SURFACE_TYPE,EGL14.EGL_PBUFFER_BIT,EGL14.EGL_NONE},0,configs,0,1,count,0);
            if(count[0]<1)throw new Exception("no EGL config");
            EGLContext context=EGL14.eglCreateContext(display,configs[0],EGL14.EGL_NO_CONTEXT,
                new int[]{EGL14.EGL_CONTEXT_CLIENT_VERSION,2,EGL14.EGL_NONE},0);
            EGLSurface surface=EGL14.eglCreatePbufferSurface(display,configs[0],
                new int[]{EGL14.EGL_WIDTH,1,EGL14.EGL_HEIGHT,1,EGL14.EGL_NONE},0);
            if(!EGL14.eglMakeCurrent(display,surface,surface,context))throw new Exception("eglMakeCurrent");
            put("gpuVendor",GLES20.glGetString(GLES20.GL_VENDOR));
            put("gpuRenderer",GLES20.glGetString(GLES20.GL_RENDERER));
            put("gpuVersion",GLES20.glGetString(GLES20.GL_VERSION));
            EGL14.eglMakeCurrent(display,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_CONTEXT);
            EGL14.eglDestroySurface(display,surface);EGL14.eglDestroyContext(display,context);EGL14.eglTerminate(display);
        }catch(Exception e){put("gpuError",e.toString());}
        try {
            TelephonyManager telephony=(TelephonyManager)getSystemService(TELEPHONY_SERVICE);
            put("simOperator",telephony.getSimOperator());put("simOperatorName",telephony.getSimOperatorName());
        }catch(Exception e){put("telephonyError",e.toString());}
        try {put("cpuinfo",new String(Files.readAllBytes(new File("/proc/cpuinfo").toPath()),StandardCharsets.UTF_8));}
        catch(Exception e) {put("cpuError",e.toString());}
        sensors = (SensorManager)getSystemService(SENSOR_SERVICE);
        JSONArray list = new JSONArray();
        for(Sensor sensor:sensors.getSensorList(Sensor.TYPE_ALL)) {
            JSONObject s = new JSONObject();
            try {s.put("type",sensor.getType());s.put("name",sensor.getName());s.put("vendor",sensor.getVendor());list.put(s);}
            catch(Exception ignored){}
        }
        put("sensors",list);
        for(int type:new int[]{Sensor.TYPE_LIGHT,Sensor.TYPE_PROXIMITY}) {
            Sensor sensor=sensors.getDefaultSensor(type);
            if(sensor!=null) sensors.registerListener(this,sensor,SensorManager.SENSOR_DELAY_NORMAL);
        }
        new Handler().postDelayed(()->{
            sensors.unregisterListener(this);put("sensorEvents",events);
            try {
                File output = new File(getFilesDir(),"report.json.tmp");
                try(FileOutputStream stream=new FileOutputStream(output)) {
                    stream.write(report.toString(2).getBytes(StandardCharsets.UTF_8));stream.getFD().sync();
                }
                if(!output.renameTo(new File(getFilesDir(),"report.json"))) throw new Exception("rename failed");
                text.setText("HChanger · Thông tin trên máy\n\n"+
                    "Model: "+Build.MODEL+"\nHãng: "+Build.BRAND+"\nNhà sản xuất: "+Build.MANUFACTURER+
                    "\nProduct: "+Build.PRODUCT+"\nDevice: "+Build.DEVICE+
                    "\n\nAndroid: "+Build.VERSION.RELEASE+" (API "+Build.VERSION.SDK_INT+")"+
                    "\nRAM báo cho app: "+String.format(java.util.Locale.ROOT,"%.1f",report.optLong("memoryTotal")/1073741824.0)+" GB"+
                    "\nGPU: "+report.optString("gpuRenderer")+
                    "\nCPU: "+Runtime.getRuntime().availableProcessors()+" lõi"+
                    "\nMàn hình: "+report.optInt("width")+" × "+report.optInt("height")+" · DPI "+report.optInt("dpi")+
                    "\n\nFingerprint:\n"+Build.FINGERPRINT+
                    "\n\nĐo qua API ứng dụng. Phần cứng vẫn là S9.\nGPS trong báo cáo là phép thử, không phải vị trí thực.");
            }catch(Exception e){text.setText(e.toString());}
        },12000);
    }
    @Override public void onSensorChanged(SensorEvent event) {
        if(events.length()>=30)return;
        try {JSONObject e=new JSONObject();e.put("type",event.sensor.getType());e.put("timestamp",event.timestamp);
            JSONArray values=new JSONArray();for(float v:event.values)values.put(v);e.put("values",values);events.put(e);
        } catch(Exception ignored){}
    }
    @Override public void onAccuracyChanged(Sensor sensor,int accuracy) {}
    @Override public void onDestroy(){if(sensors!=null)sensors.unregisterListener(this);super.onDestroy();}
}
