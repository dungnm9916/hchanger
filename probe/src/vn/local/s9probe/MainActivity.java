package vn.local.s9probe;

import android.app.Activity;
import android.app.ActivityManager;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.SystemClock;
import android.os.StatFs;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.system.Os;
import android.system.OsConstants;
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
import android.opengl.GLES10;
import android.telephony.TelephonyManager;
import android.net.wifi.WifiManager;
import android.net.wifi.WifiInfo;
import org.json.JSONObject;
import org.json.JSONArray;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.FileInputStream;
import java.io.RandomAccessFile;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.net.NetworkInterface;
import java.net.InetAddress;
import java.util.Enumeration;
import java.util.UUID;

/** Local QA probe. Read-only APIs; denied/restricted getters remain unmeasured. */
public class MainActivity extends Activity implements SensorEventListener {
    private final JSONObject report = new JSONObject();
    private final JSONArray events = new JSONArray();
    private final JSONObject observations = new JSONObject();
    private final JSONObject provenance = new JSONObject();
    private final long startedElapsed = SystemClock.elapsedRealtime();
    private SensorManager sensors;
    private TextView text;
    private interface ReadValue {Object get() throws Exception;}
    /** Pure classification; OBSERVED means read succeeded, never validation PASS. */
    static final class ObservationStatus {
        static String value(Object value) {
            if(value==null)return "UNAVAILABLE";
            if(value instanceof String) {
                String text=((String)value).trim();
                if(text.isEmpty() || text.equalsIgnoreCase("unknown") || text.equals("<unknown ssid>") ||
                   text.equals("02:00:00:00:00:00") || text.equals("<unknown>"))return "UNKNOWN";
            }
            return "OBSERVED";
        }
        static String error(Throwable error) {
            while(error.getCause()!=null && error.getCause()!=error)error=error.getCause();
            if(error instanceof SecurityException || error instanceof java.nio.file.AccessDeniedException)
                return "PERMISSION_DENIED";
            String message=error.getMessage();
            if(error instanceof java.io.IOException && message!=null &&
               (message.contains("Permission denied") || message.contains("EACCES")))return "PERMISSION_DENIED";
            return "UNAVAILABLE";
        }
    }
    private void measure(String key,ReadValue reader) {
        measure(key,source(key),layer(key),reader);
    }
    private void measure(String key,String source,String layer,ReadValue reader) {
        try {Object value=reader.get();put(key,value);observe(key,source,layer,value,null);}
        catch(Exception | LinkageError e) {put(key+"Error",e.getClass().getSimpleName()+": "+e.getMessage());observe(key,source,layer,null,e);}
    }
    private String source(String key) {
        if(key.equals("bootId") || key.equals("bootIdAfter"))return "/proc/sys/kernel/random/boot_id:java.nio.file.Files.readAllBytes";
        if(key.equals("procVersion"))return "/proc/version:java.nio.file.Files.readAllBytes";
        if(key.equals("procUptime"))return "/proc/uptime:java.nio.file.Files.readAllBytes";
        if(key.equals("cpuinfo"))return "/proc/cpuinfo:java.nio.file.Files.readAllBytes";
        if(key.equals("cpuMaxFrequenciesKHz"))return "cpu*/cpufreq/cpuinfo_max_freq:java.nio.file.Files.readAllBytes";
        if(key.equals("cpuStreamMaxFrequenciesKHz"))return "cpu*/cpufreq/cpuinfo_max_freq:java.io.FileInputStream";
        if(key.equals("cpuRandomAccessMaxFrequenciesKHz"))return "cpu*/cpufreq/cpuinfo_max_freq:java.io.RandomAccessFile";
        if(key.equals("cpuOsMaxFrequenciesKHz"))return "cpu*/cpufreq/cpuinfo_max_freq:android.system.Os.open";
        if(key.startsWith("cpu") || key.equals("procVersion") || key.equals("procUptime") || key.equals("bootId"))return "java.io/proc-sys:"+key;
        if(key.startsWith("gpuEs20InEs1"))return "android.opengl.GLES20.glGetString.in_ES1_context";
        if(key.startsWith("gpuEs1"))return "android.opengl.GLES10.glGetString";
        if(key.startsWith("gpu"))return "android.opengl.GLES20.glGetString";
        if(key.startsWith("kernel") || key.equals("uidOs"))return "android.system.Os";
        if(key.equals("build") || key.equals("socManufacturer") || key.equals("serial"))return "android.os.Build";
        if(key.startsWith("sim") || key.startsWith("networkOperator") || key.equals("imei") || key.equals("meid") || key.equals("subscriberId") || key.equals("line1Number"))return "android.telephony.TelephonyManager";
        if(key.startsWith("wifi") || key.equals("bssid"))return "android.net.wifi.WifiInfo";
        if(key.startsWith("memory"))return "android.app.ActivityManager.MemoryInfo";
        if(key.equals("width") || key.equals("height") || key.equals("dpi"))return "android.view.Display";
        if(key.equals("platform"))return "android.os.SystemProperties.get(ro.board.platform):reflection";
        if(key.equals("locale"))return "java.util.Locale.getDefault";
        if(key.equals("timezone"))return "java.util.TimeZone.getDefault";
        if(key.equals("sensors") || key.equals("sensorEvents"))return "android.hardware.SensorManager";
        if(key.equals("gpsFix"))return "android.location.LocationManager.getLastKnownLocation(gps)";
        if(key.equals("latitude") || key.equals("longitude") || key.equals("altitude") || key.equals("speed") ||
           key.equals("bearing") || key.equals("accuracy") || key.equals("verticalAccuracy") || key.equals("speedAccuracy") || key.equals("bearingAccuracy"))
            return "android.location.Location:controlled-getter-not-provider-fix";
        if(key.equals("runtimeAvailableProcessors"))return "java.lang.Runtime.availableProcessors";
        if(key.equals("uidProcess"))return "android.os.Process.myUid";
        if(key.equals("osVersion"))return "java.lang.System.getProperty(os.version)";
        if(key.equals("elapsedRealtime"))return "android.os.SystemClock.elapsedRealtime";
        if(key.startsWith("firstInstall") || key.startsWith("lastUpdate"))return "android.content.pm.PackageManager";
        return "legacy-java-collector:"+key;
    }
    private String layer(String key) {return key.startsWith("kernel") || key.equals("uidOs") || key.equals("cpuOsMaxFrequenciesKHz") ? "ANDROID_OS_BRIDGE" : "JAVA";}
    private void observe(String key,String source,String layer,Object value,Throwable error) {
        try {
            JSONObject entry=new JSONObject();entry.put("source",source);entry.put("layer",layer);
            String status=error==null?ObservationStatus.value(value==JSONObject.NULL?null:value):ObservationStatus.error(error);
            if(error==null && value instanceof JSONArray) {
                JSONArray array=(JSONArray)value;int unavailable=0;
                for(int i=0;i<array.length();i++)if(array.isNull(i))unavailable++;
                if(unavailable>0)status=unavailable==array.length()?"UNAVAILABLE":"PARTIAL";
            }
            entry.put("status",status);
            entry.put("elapsed_realtime_ms",SystemClock.elapsedRealtime());
            if(error==null)entry.put("value",value==null?JSONObject.NULL:value);
            else {entry.put("error_class",error.getClass().getName());entry.put("error",String.valueOf(error.getMessage()));}
            observations.put(key,entry);
        }catch(Exception ignored){}
    }
    private void put(String k, Object v) {
        try {report.put(k,v);} catch(Exception ignored){}
        if(!k.endsWith("Error"))observe(k,source(k),layer(k),v,null);
        else observe(k.substring(0,k.length()-5),source(k.substring(0,k.length()-5)),layer(k),null,new Exception(String.valueOf(v)));
    }
    private String readSmallFile(String path) throws Exception {
        try(FileInputStream input=new FileInputStream(path);ByteArrayOutputStream output=new ByteArrayOutputStream()) {
            byte[] buffer=new byte[256];int count;
            while((count=input.read(buffer))!=-1) {output.write(buffer,0,count);if(output.size()>4096)throw new java.io.IOException("oversized sysfs value");}
            String value=new String(output.toByteArray(),StandardCharsets.UTF_8).trim();
            if(value.isEmpty())throw new java.io.IOException("empty sysfs value");
            return value;
        }
    }
    private void collectExtended() {
        for(String[] spec:new String[][]{{"Current","scaling_cur_freq"},{"Min","cpuinfo_min_freq"},{"Max","cpuinfo_max_freq"}}) {
            JSONArray values=new JSONArray();
            int cores=Math.min(256,Runtime.getRuntime().availableProcessors());
            for(int core=0;core<cores;core++) {
                String path="/sys/devices/system/cpu/cpu"+core+"/cpufreq/"+spec[1];
                String key="cpu.frequency."+spec[0].toLowerCase(java.util.Locale.ROOT)+"."+core;
                try {String value=readSmallFile(path);values.put(value);observe(key,path,"JAVA_FILEINPUTSTREAM",value,null);}
                catch(Exception e){values.put(JSONObject.NULL);observe(key,path,"JAVA_FILEINPUTSTREAM",null,e);}
            }
            // New fields deliberately do not overwrite the legacy NIO/stream/RAF arrays.
            // Max stream is collected above as well; retain the legacy cpuMaxFrequenciesKHz NIO result.
            if(!spec[0].equals("Max"))put("cpu"+spec[0]+"FrequenciesKHz",values);
            else put("cpuObservedMaxFrequenciesKHz",values);
        }
        measure("storageTotalBytes","StatFs(getFilesDir).getTotalBytes","JAVA",()->new StatFs(getFilesDir().getAbsolutePath()).getTotalBytes());
        measure("storageAvailableBytes","StatFs(getFilesDir).getAvailableBytes","JAVA",()->new StatFs(getFilesDir().getAbsolutePath()).getAvailableBytes());
        measure("networkInterfaces","java.net.NetworkInterface.getNetworkInterfaces","JAVA",()->{
            JSONArray result=new JSONArray();Enumeration<NetworkInterface> interfaces=NetworkInterface.getNetworkInterfaces();
            if(interfaces==null)throw new java.io.IOException("No interface enumeration available");
            while(interfaces.hasMoreElements()) {
                NetworkInterface net=interfaces.nextElement();JSONObject entry=new JSONObject();entry.put("name",net.getName());
                JSONArray addresses=new JSONArray();Enumeration<InetAddress> all=net.getInetAddresses();
                while(all.hasMoreElements())addresses.put(all.nextElement().getHostAddress());entry.put("addresses",addresses);result.put(entry);
            }return result;
        });
        measure("bluetoothEnabled","BluetoothAdapter.isEnabled","JAVA",()->bluetooth().isEnabled());
        measure("bluetoothName","BluetoothAdapter.getName","JAVA",()->bluetooth().getName());
        measure("bluetoothAddress","BluetoothAdapter.getAddress","JAVA",()->bluetooth().getAddress());
    }
    private BluetoothAdapter bluetooth() throws Exception {
        BluetoothManager manager=(BluetoothManager)getSystemService(BLUETOOTH_SERVICE);
        BluetoothAdapter adapter=manager==null?null:manager.getAdapter();
        if(adapter==null)throw new java.io.IOException("Bluetooth adapter unavailable");return adapter;
    }
    private void collectNativeOptional() {
        JSONObject metadata=new JSONObject();
        try {
            metadata.put("bundled",NativeBuildConfig.BUNDLED);metadata.put("generation",JSONObject.NULL);
            metadata.put("generation_status","UNKNOWN");metadata.put("library_loaded",false);metadata.put("jni_invoked",false);
            String status="NOT_BUNDLED";
            if(NativeBuildConfig.BUNDLED) {
                metadata.put("bundled_abi",NativeBuildConfig.ABI);metadata.put("bundled_sha256",NativeBuildConfig.LIB_SHA256);
                Class<?> wrapper=Class.forName("vn.local.otistx.probe.NativeCollector");
                // Null while dispatch outcome is unknown; never infer invocation from APK contents.
                metadata.put("library_loaded",JSONObject.NULL);metadata.put("jni_invoked",JSONObject.NULL);
                Object result=wrapper.getMethod("collectResult",String.class).invoke(null,getFilesDir().getAbsolutePath());
                Class<?> resultType=result.getClass();
                status=(String)resultType.getField("status").get(result);
                boolean loaded=resultType.getField("libraryLoaded").getBoolean(result);
                Boolean invoked=(Boolean)resultType.getField("jniInvoked").get(result);
                metadata.put("library_loaded",loaded);metadata.put("jni_invoked",invoked==null?JSONObject.NULL:invoked);
                String raw=(String)resultType.getField("rawJson").get(result);
                if(raw==null || raw.length()>132096)throw new java.io.IOException("Native JSON missing or oversized");
                metadata.put("raw_json",raw);JSONObject decoded=new JSONObject(raw);
                if("INVOKED".equals(status) && Boolean.TRUE.equals(invoked) && "NATIVE_APP".equals(decoded.optString("source"))) {
                    JSONObject nativeReadings=decoded.optJSONObject("observations");
                    if(nativeReadings!=null)report.put("nativeObservations",nativeReadings);
                }
            }
            metadata.put("status",status);provenance.put("jni_collector_status",status);
        }catch(Exception | LinkageError error) {
            try {metadata.put("status","UNAVAILABLE");metadata.put("error",error.getClass().getName()+": "+error.getMessage());
                provenance.put("jni_collector_status","UNAVAILABLE");}catch(Exception ignored){}
        }
        // Do not route this envelope through put()/observe(): unavailable JSON is not an observed measurement.
        try {report.put("nativeCollector",metadata);}catch(Exception ignored){}
    }

    private void collectGpuOptional(String skipped) {collectGpuOptional(skipped,false);}
    private void collectGpuOptional(String skipped,boolean es1) {
        JSONObject metadata=new JSONObject();
        try {
            metadata.put("bundled",NativeBuildConfig.GPU_BUNDLED);metadata.put("generation",JSONObject.NULL);
            metadata.put("generation_status","UNKNOWN");metadata.put("library_loaded",false);metadata.put("jni_invoked",false);
            metadata.put("invocation_attempted",false);
            String status="NOT_BUNDLED";
            if(NativeBuildConfig.GPU_BUNDLED) {
                metadata.put("bundled_abi",NativeBuildConfig.GPU_ABI);metadata.put("bundled_sha256",NativeBuildConfig.GPU_LIB_SHA256);
                if(skipped!=null) {
                    status="UNAVAILABLE";metadata.put("error_code",skipped);
                    metadata.put("library_loaded",JSONObject.NULL);metadata.put("invocation_attempted",false);
                }
                else {
                    metadata.put("library_loaded",JSONObject.NULL);metadata.put("jni_invoked",JSONObject.NULL);
                    metadata.put("invocation_attempted",JSONObject.NULL);
                    Class<?> wrapper=Class.forName("vn.local.otistx.probe.GpuCollector");
                    Object result=wrapper.getMethod(es1?"collectEs1Result":"collectResult").invoke(null);
                    Class<?> type=result.getClass();status=(String)type.getField("status").get(result);
                    Boolean invoked=(Boolean)type.getField("jniInvoked").get(result);
                    metadata.put("library_loaded",type.getField("libraryLoaded").getBoolean(result));
                    metadata.put("jni_invoked",invoked==null?JSONObject.NULL:invoked);
                    metadata.put("invocation_attempted",type.getField("invocationAttempted").getBoolean(result));
                    String raw=(String)type.getField("rawJson").get(result);
                    if(raw==null || raw.length()>132096)throw new java.io.IOException("GPU JSON missing or oversized");
                    metadata.put("raw_json",raw);JSONObject decoded=new JSONObject(raw);
                    if("INVOKED".equals(status) && Boolean.TRUE.equals(invoked) && "NATIVE_GPU".equals(decoded.optString("source"))) {
                        JSONObject mirror=new JSONObject();
                        if(es1 && decoded.optJSONObject("egl_gles1")!=null)mirror.put("egl_gles1",decoded.getJSONObject("egl_gles1"));
                        if(!es1 && decoded.optJSONObject("egl_gles")!=null)mirror.put("egl_gles",decoded.getJSONObject("egl_gles"));
                        if(!es1 && decoded.optJSONObject("vulkan")!=null)mirror.put("vulkan",decoded.getJSONObject("vulkan"));
                        report.put(es1?"gpuEs1Observations":"gpuObservations",mirror);
                    }
                }
            }
            // INVOKED describes JNI dispatch only. Component PARTIAL/UNAVAILABLE remain in raw_json.
            metadata.put("status",status);provenance.put(es1?"gpu_es1_collector_status":"gpu_collector_status",status);
        }catch(Exception | LinkageError error) {
            try {metadata.put("status","UNAVAILABLE");metadata.put("error",error.getClass().getName()+": "+error.getMessage());
                provenance.put(es1?"gpu_es1_collector_status":"gpu_collector_status","UNAVAILABLE");}catch(Exception ignored){}
        }
        try {report.put(es1?"gpuEs1Collector":"gpuCollector",metadata);}catch(Exception ignored){}
    }
    private void markEs1NotQueried() {
        try {
            JSONObject values=new JSONObject();
            for(String name:new String[]{"vendor","renderer","version"}) {
                JSONObject entry=new JSONObject();entry.put("source","android.opengl.GLES10.glGetString");
                entry.put("layer","JAVA");entry.put("status","UNAVAILABLE");entry.put("query_attempted",false);
                entry.put("api_error_code",JSONObject.NULL);entry.put("truncated",false);entry.put("value",JSONObject.NULL);
                entry.put("error_code","ES1_CONTEXT_NOT_READY");values.put(name,entry);
                String key="gpuEs1"+Character.toUpperCase(name.charAt(0))+name.substring(1);
                observations.put(key,entry);report.put(key,JSONObject.NULL);
            }
            report.put("javaEs1GpuObservations",values);
        }catch(Exception ignored){}
    }
    private void readEs1String(String key,String name,int token) {
        try {
            String value=GLES10.glGetString(token);int error=GLES10.glGetError();
            boolean truncated=value!=null && value.length()>4096;
            if(truncated) {
                int end=4096;
                if(Character.isHighSurrogate(value.charAt(end-1)) && Character.isLowSurrogate(value.charAt(end)))end--;
                value=value.substring(0,end);
            }
            String status=error!=GLES10.GL_NO_ERROR?"UNAVAILABLE":ObservationStatus.value(value);
            if(truncated && "OBSERVED".equals(status))status="PARTIAL";
            JSONObject entry=new JSONObject();entry.put("source","android.opengl.GLES10.glGetString");entry.put("layer","JAVA");
            entry.put("api_domain","GL");entry.put("api_error_code",error);entry.put("status",status);
            entry.put("query_attempted",true);entry.put("truncated",truncated);
            entry.put("value",error==GLES10.GL_NO_ERROR && value!=null?value:JSONObject.NULL);
            entry.put("elapsed_realtime_ms",SystemClock.elapsedRealtime());
            if(error!=GLES10.GL_NO_ERROR)entry.put("error_code","GL_QUERY_ERROR");
            else if(value==null)entry.put("error_code","GL_STRING_NULL");
            if("version".equals(name))entry.put("reference_authenticity","NOT_VERIFIED");
            observations.put(key,entry);report.put(key,entry.get("value"));
            report.getJSONObject("javaEs1GpuObservations").put(name,entry);
        }catch(Exception | LinkageError failure) {
            try {
                JSONObject entry=new JSONObject();entry.put("source","android.opengl.GLES10.glGetString");entry.put("layer","JAVA");
                entry.put("status","UNAVAILABLE");entry.put("query_attempted",true);entry.put("api_error_code",JSONObject.NULL);
                entry.put("truncated",JSONObject.NULL);
                entry.put("value",JSONObject.NULL);entry.put("error_class",failure.getClass().getName());
                observations.put(key,entry);report.put(key,JSONObject.NULL);
                report.getJSONObject("javaEs1GpuObservations").put(name,entry);
            }catch(Exception ignored){}
        }
    }
    private void markEs20InEs1NotQueried() {
        try {
            JSONObject values=new JSONObject();
            for(String name:new String[]{"vendor","renderer","version"}) {
                JSONObject entry=new JSONObject();entry.put("source","android.opengl.GLES20.glGetString.in_ES1_context");
                entry.put("layer","JAVA");entry.put("api_domain","GL");entry.put("status","NOT_QUERIED");
                entry.put("query_attempted",false);entry.put("api_error_code",JSONObject.NULL);
                entry.put("truncated",false);entry.put("value",JSONObject.NULL);entry.put("error_code","ES1_CONTEXT_NOT_READY");
                values.put(name,entry);
                String key="gpuEs20InEs1"+Character.toUpperCase(name.charAt(0))+name.substring(1);
                observations.put(key,entry);report.put(key,JSONObject.NULL);
            }
            report.put("javaEs20InEs1GpuObservations",values);
        }catch(Exception ignored){}
    }
    private void readEs20InEs1String(String key,String name,int token) {
        try {
            String value=GLES20.glGetString(token);int error=GLES20.glGetError();
            boolean truncated=value!=null && value.length()>4096;
            if(truncated) {
                int end=4096;
                if(Character.isHighSurrogate(value.charAt(end-1)) && Character.isLowSurrogate(value.charAt(end)))end--;
                value=value.substring(0,end);
            }
            String status=error!=GLES20.GL_NO_ERROR?"UNAVAILABLE":ObservationStatus.value(value);
            if(truncated && "OBSERVED".equals(status))status="PARTIAL";
            JSONObject entry=new JSONObject();entry.put("source","android.opengl.GLES20.glGetString.in_ES1_context");
            entry.put("layer","JAVA");entry.put("api_domain","GL");entry.put("api_error_code",error);entry.put("status",status);
            entry.put("query_attempted",true);entry.put("truncated",truncated);
            entry.put("value",error==GLES20.GL_NO_ERROR && value!=null?value:JSONObject.NULL);
            entry.put("elapsed_realtime_ms",SystemClock.elapsedRealtime());
            if(error!=GLES20.GL_NO_ERROR)entry.put("error_code","GL_QUERY_ERROR");
            else if(value==null)entry.put("error_code","GL_STRING_NULL");
            if("version".equals(name))entry.put("reference_authenticity","NOT_VERIFIED");
            observations.put(key,entry);report.put(key,entry.get("value"));
            report.getJSONObject("javaEs20InEs1GpuObservations").put(name,entry);
        }catch(Exception | LinkageError failure) {
            try {
                JSONObject entry=new JSONObject();entry.put("source","android.opengl.GLES20.glGetString.in_ES1_context");
                entry.put("layer","JAVA");entry.put("api_domain","GL");entry.put("status","UNAVAILABLE");
                entry.put("query_attempted",true);entry.put("api_error_code",JSONObject.NULL);entry.put("truncated",JSONObject.NULL);
                entry.put("value",JSONObject.NULL);entry.put("error_class",failure.getClass().getName());
                observations.put(key,entry);report.put(key,JSONObject.NULL);
                report.getJSONObject("javaEs20InEs1GpuObservations").put(name,entry);
            }catch(Exception ignored){}
        }
    }
    private void collectGraphics() {collectGraphicsContext(2);collectGraphicsContext(1);}
    private void collectGraphicsContext(int clientVersion) {
        final boolean es1=clientVersion==1;
        if(es1) {markEs1NotQueried();markEs20InEs1NotQueried();}
        EGLDisplay oldDisplay=EGL14.eglGetCurrentDisplay();
        EGLContext oldContext=EGL14.eglGetCurrentContext();
        EGLSurface oldDraw=EGL14.eglGetCurrentSurface(EGL14.EGL_DRAW),oldRead=EGL14.eglGetCurrentSurface(EGL14.EGL_READ);
        int oldApi=EGL14.eglQueryAPI();
        EGLDisplay display=EGL14.EGL_NO_DISPLAY;
        EGLContext context=EGL14.EGL_NO_CONTEXT;
        EGLSurface surface=EGL14.EGL_NO_SURFACE;
        JSONObject lifecycle=new JSONObject();boolean gpuAttempted=false,initialized=false;
        try {
            display=!oldDisplay.equals(EGL14.EGL_NO_DISPLAY)?oldDisplay:EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
            if(display.equals(EGL14.EGL_NO_DISPLAY))throw new java.io.IOException("eglGetDisplay:"+EGL14.eglGetError());
            if(oldDisplay.equals(EGL14.EGL_NO_DISPLAY)) {
                if(!EGL14.eglInitialize(display,new int[2],0,new int[2],0))throw new java.io.IOException("eglInitialize:"+EGL14.eglGetError());
                initialized=true;
            }
            if(!EGL14.eglBindAPI(EGL14.EGL_OPENGL_ES_API))throw new java.io.IOException("eglBindAPI:"+EGL14.eglGetError());
            EGLConfig[] configs=new EGLConfig[1];int[] count=new int[1];
            if(!EGL14.eglChooseConfig(display,new int[]{EGL14.EGL_RENDERABLE_TYPE,es1?EGL14.EGL_OPENGL_ES_BIT:EGL14.EGL_OPENGL_ES2_BIT,
                EGL14.EGL_SURFACE_TYPE,EGL14.EGL_PBUFFER_BIT,EGL14.EGL_NONE},0,configs,0,1,count,0) || count[0]<1)
                throw new java.io.IOException("eglChooseConfig:"+EGL14.eglGetError());
            context=EGL14.eglCreateContext(display,configs[0],EGL14.EGL_NO_CONTEXT,new int[]{EGL14.EGL_CONTEXT_CLIENT_VERSION,clientVersion,EGL14.EGL_NONE},0);
            if(context.equals(EGL14.EGL_NO_CONTEXT))throw new java.io.IOException("eglCreateContext:"+EGL14.eglGetError());
            if(es1) {
                int[] actual=new int[1];
                if(!EGL14.eglQueryContext(display,context,EGL14.EGL_CONTEXT_CLIENT_VERSION,actual,0))throw new java.io.IOException("eglQueryContext.ES1:"+EGL14.eglGetError());
                lifecycle.put("actual_gles_client_version",actual[0]);
                if(actual[0]!=1)throw new java.io.IOException("Unexpected ES1 client version:"+actual[0]);
            }
            surface=EGL14.eglCreatePbufferSurface(display,configs[0],new int[]{EGL14.EGL_WIDTH,1,EGL14.EGL_HEIGHT,1,EGL14.EGL_NONE},0);
            if(surface.equals(EGL14.EGL_NO_SURFACE))throw new java.io.IOException("eglCreatePbufferSurface:"+EGL14.eglGetError());
            if(!EGL14.eglMakeCurrent(display,surface,surface,context))throw new java.io.IOException("eglMakeCurrent:"+EGL14.eglGetError());
            if(es1) {
                readEs1String("gpuEs1Vendor","vendor",GLES10.GL_VENDOR);
                readEs1String("gpuEs1Renderer","renderer",GLES10.GL_RENDERER);
                readEs1String("gpuEs1Version","version",GLES10.GL_VERSION);
                readEs20InEs1String("gpuEs20InEs1Vendor","vendor",GLES20.GL_VENDOR);
                readEs20InEs1String("gpuEs20InEs1Renderer","renderer",GLES20.GL_RENDERER);
                readEs20InEs1String("gpuEs20InEs1Version","version",GLES20.GL_VERSION);
            } else {
                put("gpuVendor",GLES20.glGetString(GLES20.GL_VENDOR));put("gpuRenderer",GLES20.glGetString(GLES20.GL_RENDERER));put("gpuVersion",GLES20.glGetString(GLES20.GL_VERSION));
            }
            gpuAttempted=true;collectGpuOptional(null,es1);
        }catch(Exception failure) {
            put(es1?"gpuEs1Error":"gpuError",failure.toString());
            if(!gpuAttempted) {
                EGLContext current=EGL14.eglGetCurrentContext();
                boolean safe=current.equals(EGL14.EGL_NO_CONTEXT) || (!context.equals(EGL14.EGL_NO_CONTEXT) && current.equals(context));
                gpuAttempted=true;collectGpuOptional(safe?null:"NO_SAFE_OWNED_GL_CONTEXT",es1);
            }
        }finally {
            // Display initialization does not establish exclusive ownership. Never terminate a shared display.
            try {
                lifecycle.put("requested_gles_client_version",clientVersion);
                lifecycle.put("initialized_by_probe",initialized);lifecycle.put("display_terminated",false);
                lifecycle.put("termination_policy","SHARED_DISPLAY_OWNERSHIP_UNPROVEN");
                lifecycle.put("status","PARTIAL");lifecycle.put("possible_impact","Context switch/flush and EGL error state; initialization may remain until process exit");
                lifecycle.put("owned_context_created",!context.equals(EGL14.EGL_NO_CONTEXT));
                lifecycle.put("owned_surface_created",!surface.equals(EGL14.EGL_NO_SURFACE));
                boolean apiRestored=EGL14.eglBindAPI(oldApi);lifecycle.put("api_restore_call",apiRestored);
                if(!apiRestored)lifecycle.put("api_restore_error",EGL14.eglGetError());
                boolean bindingRestored;
                if(!oldDisplay.equals(EGL14.EGL_NO_DISPLAY))bindingRestored=EGL14.eglMakeCurrent(oldDisplay,oldDraw,oldRead,oldContext);
                else if(!display.equals(EGL14.EGL_NO_DISPLAY))bindingRestored=EGL14.eglMakeCurrent(display,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_CONTEXT);
                else bindingRestored=EGL14.eglGetCurrentContext().equals(oldContext);
                lifecycle.put("binding_restore_call",bindingRestored);
                if(!bindingRestored)lifecycle.put("binding_restore_error",EGL14.eglGetError());
                lifecycle.put("binding_readback_matches",EGL14.eglGetCurrentDisplay().equals(oldDisplay) && EGL14.eglGetCurrentContext().equals(oldContext)
                    && EGL14.eglGetCurrentSurface(EGL14.EGL_DRAW).equals(oldDraw) && EGL14.eglGetCurrentSurface(EGL14.EGL_READ).equals(oldRead) && EGL14.eglQueryAPI()==oldApi);
                if(!surface.equals(EGL14.EGL_NO_SURFACE)) {
                    boolean destroyed=EGL14.eglDestroySurface(display,surface);lifecycle.put("owned_surface_destroy_call",destroyed);
                    if(!destroyed)lifecycle.put("surface_destroy_error",EGL14.eglGetError());
                }
                if(!context.equals(EGL14.EGL_NO_CONTEXT)) {
                    boolean destroyed=EGL14.eglDestroyContext(display,context);lifecycle.put("owned_context_destroy_call",destroyed);
                    if(!destroyed)lifecycle.put("context_destroy_error",EGL14.eglGetError());
                }
            }catch(Exception | LinkageError failure) {try {lifecycle.put("cleanup_error",failure.toString());}catch(Exception ignored){}}
            try {report.put(es1?"javaEs1GpuLifecycle":"javaGpuLifecycle",lifecycle);}catch(Exception ignored){}
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        text = new TextView(this); text.setTextSize(17); text.setTextColor(Color.rgb(238,235,244)); text.setPadding(30,36,30,36);
        ScrollView scroll=new ScrollView(this); scroll.setBackgroundColor(Color.rgb(25,25,31)); scroll.addView(text); setContentView(scroll);
        text.setText("HChanger · Kiểm tra thông tin\n\nĐang đọc dữ liệu thiết bị…");
        put("schema",1); put("capturedMillis",System.currentTimeMillis());
        try {
            provenance.put("schema",1);provenance.put("collector_version","otistx-java-0.1");
            provenance.put("run_id",UUID.randomUUID().toString());provenance.put("package",getPackageName());
            provenance.put("uid",android.os.Process.myUid());provenance.put("pid",android.os.Process.myPid());
            provenance.put("process_name",android.app.Application.getProcessName());
            provenance.put("process_64_bit",android.os.Process.is64Bit());
            provenance.put("supported_abis",new JSONArray(java.util.Arrays.asList(Build.SUPPORTED_ABIS)));
            provenance.put("started_wall_time_ms",System.currentTimeMillis());provenance.put("started_elapsed_ms",startedElapsed);
            provenance.put("generation",JSONObject.NULL);provenance.put("generation_status","UNKNOWN");
            provenance.put("jni_collector_status","NOT_BUNDLED");
            report.put("provenance",provenance);report.put("observations",observations);
        }catch(Exception ignored){}
        collectNativeOptional();
        JSONObject build = new JSONObject();
        try {
            build.put("brand",Build.BRAND); build.put("manufacturer",Build.MANUFACTURER);
            build.put("model",Build.MODEL); build.put("device",Build.DEVICE); build.put("product",Build.PRODUCT);
            build.put("board",Build.BOARD); build.put("hardware",Build.HARDWARE); build.put("fingerprint",Build.FINGERPRINT);
            build.put("release",Build.VERSION.RELEASE); build.put("api",Build.VERSION.SDK_INT);
            build.put("sdk",String.valueOf(Build.VERSION.SDK_INT));build.put("id",Build.ID);
            build.put("incremental",Build.VERSION.INCREMENTAL);build.put("security_patch",Build.VERSION.SECURITY_PATCH);
            build.put("timeMillis",Build.TIME);build.put("tags",Build.TAGS);build.put("type",Build.TYPE);
            build.put("user",Build.USER);build.put("host",Build.HOST);build.put("bootloader",Build.BOOTLOADER);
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
            loc.setAltitude(12.34);loc.setSpeed(1.23f);loc.setBearing(45.6f);loc.setAccuracy(7.8f);
            loc.setVerticalAccuracyMeters(2.3f);loc.setSpeedAccuracyMetersPerSecond(0.4f);loc.setBearingAccuracyDegrees(5.6f);
            put("latitude",loc.getLatitude()); put("longitude",loc.getLongitude());
            put("altitude",loc.getAltitude());put("speed",loc.getSpeed());put("bearing",loc.getBearing());put("accuracy",loc.getAccuracy());
            put("verticalAccuracy",loc.getVerticalAccuracyMeters());put("speedAccuracy",loc.getSpeedAccuracyMetersPerSecond());put("bearingAccuracy",loc.getBearingAccuracyDegrees());
            put("locationMeaning","Controlled Location getter test, not a GPS fix");
            put("firstInstallTime",getPackageManager().getPackageInfo(getPackageName(),0).firstInstallTime);
            put("lastUpdateTime",getPackageManager().getPackageInfo(getPackageName(),0).lastUpdateTime);
        } catch(Exception e) {put("apiError",e.toString());}
        measure("locale",()->java.util.Locale.getDefault().toLanguageTag());
        measure("timezone",()->java.util.TimeZone.getDefault().getID());
        measure("platform",()->{
            Class<?> properties=Class.forName("android.os.SystemProperties");
            return properties.getMethod("get",String.class).invoke(null,"ro.board.platform");
        });
        measure("socManufacturer",()->Build.SOC_MANUFACTURER);
        measure("gpsFix",()->{
            android.location.LocationManager manager=(android.location.LocationManager)getSystemService(LOCATION_SERVICE);
            Location fix=manager.getLastKnownLocation(android.location.LocationManager.GPS_PROVIDER);
            if(fix==null)throw new Exception("No cached GPS fix");
            JSONObject value=new JSONObject();value.put("provider",fix.getProvider());
            value.put("latitude",fix.getLatitude());value.put("longitude",fix.getLongitude());
            value.put("ageMillis",(SystemClock.elapsedRealtimeNanos()-fix.getElapsedRealtimeNanos())/1000000L);
            value.put("mock",fix.isFromMockProvider());return value;
        });
        measure("bootId",()->new String(Files.readAllBytes(new File("/proc/sys/kernel/random/boot_id").toPath()),StandardCharsets.UTF_8).trim());
        try {provenance.put("boot_id",report.has("bootId")?report.get("bootId"):JSONObject.NULL);}catch(Exception ignored){}
        collectExtended();
        collectGraphics();
        try {
            TelephonyManager telephony=(TelephonyManager)getSystemService(TELEPHONY_SERVICE);
            measure("simOperator",()->telephony.getSimOperator());measure("simOperatorName",()->telephony.getSimOperatorName());
            measure("networkOperator",()->telephony.getNetworkOperator());measure("networkOperatorName",()->telephony.getNetworkOperatorName());
            JSONArray slotStates=new JSONArray();
            for(int slot=0;slot<telephony.getPhoneCount();slot++)slotStates.put(telephony.getSimState(slot));
            put("simSlotStates",slotStates);
            measure("simCountryIso",()->telephony.getSimCountryIso());measure("imei",()->telephony.getImei());
            measure("meid",()->telephony.getMeid());measure("subscriberId",()->telephony.getSubscriberId());
            measure("simSerialNumber",()->telephony.getSimSerialNumber());measure("line1Number",()->telephony.getLine1Number());
        }catch(Exception e){put("telephonyError",e.toString());}
        measure("serial",()->Build.getSerial());
        try {
            WifiInfo wifi=((WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE)).getConnectionInfo();
            measure("wifiName",()->wifi.getSSID());measure("bssid",()->wifi.getBSSID());measure("wifiMac",()->wifi.getMacAddress());
        }catch(Exception e){put("wifiError",e.toString());}
        measure("procVersion",()->new String(Files.readAllBytes(new File("/proc/version").toPath()),StandardCharsets.UTF_8).trim());
        measure("procUptime",()->new String(Files.readAllBytes(new File("/proc/uptime").toPath()),StandardCharsets.UTF_8).trim());
        JSONArray frequencies=new JSONArray(),streamFrequencies=new JSONArray(),randomFrequencies=new JSONArray(),osFrequencies=new JSONArray();
        for(int core=0;core<Runtime.getRuntime().availableProcessors();core++) {
            String cpuPath="/sys/devices/system/cpu/cpu"+core+"/cpufreq/cpuinfo_max_freq";
            File cpuFile=new File(cpuPath);
            try {frequencies.put(new String(Files.readAllBytes(cpuFile.toPath()),StandardCharsets.UTF_8).trim());}
            catch(Exception e){frequencies.put(JSONObject.NULL);}
            try(FileInputStream input=new FileInputStream(cpuFile);ByteArrayOutputStream output=new ByteArrayOutputStream()) {
                byte[] buffer=new byte[128];int count;
                while((count=input.read(buffer))!=-1) {output.write(buffer,0,count);if(output.size()>4096)throw new Exception("oversized CPU value");}
                streamFrequencies.put(new String(output.toByteArray(),StandardCharsets.UTF_8).trim());
            }catch(Exception e){streamFrequencies.put(JSONObject.NULL);}
            try(RandomAccessFile input=new RandomAccessFile(cpuFile,"r")) {
                randomFrequencies.put(input.readLine().trim());
            }catch(Exception e){randomFrequencies.put(JSONObject.NULL);}
            // android.system.Os.open read-only: routes through core-libart (Libcore.os.open) to
            // native libcore Linux.open. On the BoCai ROM this surface is redirected by the patched
            // native runtime (libpchanger_rt.so), not by a core-oj/core-libart Java hook; this reader
            // measures that natively-redirected path independently of java.io/java.nio above.
            FileDescriptor fd=null;
            try {
                fd=Os.open(cpuPath,OsConstants.O_RDONLY,0);
                ByteArrayOutputStream output=new ByteArrayOutputStream();
                byte[] buffer=new byte[128];int count;
                while((count=Os.read(fd,buffer,0,buffer.length))>0) {output.write(buffer,0,count);if(output.size()>4096)throw new Exception("oversized CPU value");}
                osFrequencies.put(new String(output.toByteArray(),StandardCharsets.UTF_8).trim());
            }catch(Exception e){osFrequencies.put(JSONObject.NULL);}
            finally{if(fd!=null)try{Os.close(fd);}catch(Exception ignored){}}
        }
        put("cpuMaxFrequenciesKHz",frequencies);
        put("cpuStreamMaxFrequenciesKHz",streamFrequencies);put("cpuRandomAccessMaxFrequenciesKHz",randomFrequencies);
        put("cpuOsMaxFrequenciesKHz",osFrequencies);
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
                provenance.put("finished_elapsed_ms",SystemClock.elapsedRealtime());
                measure("bootIdAfter", "/proc/sys/kernel/random/boot_id", "JAVA_NIO",()->new String(Files.readAllBytes(new File("/proc/sys/kernel/random/boot_id").toPath()),StandardCharsets.UTF_8).trim());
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
