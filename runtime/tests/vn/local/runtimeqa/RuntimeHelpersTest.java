package vn.local.runtimeqa;
import java.util.Base64;
import java.util.List;
import java.util.Properties;
import sun.nio.fs.HChangerNio;
import android.util.HChangerTelephony;
import android.util.HChangerWifi;

public class RuntimeHelpersTest {
    private static int checks;
    private static void equal(Object expected,Object actual) {
        checks++;
        if(expected==null ? actual!=null : !expected.equals(actual))throw new AssertionError("expected="+expected+" actual="+actual);
    }
    public static void main(String[] args) {
        Properties config=new Properties();
        config.setProperty("schema","1");config.setProperty("cpu.enabled","true");
        config.setProperty("cpu.coreCount","8");config.setProperty("generation",String.join("",java.util.Collections.nCopies(64,"a")));
        config.setProperty("sim.mode","virtual");config.setProperty("operator.numeric","45002");config.setProperty("operator.name","KT");
        equal("cpu7-maxfreq",HChangerNio.select("/sys/devices/system/cpu/cpu7/cpufreq/cpuinfo_max_freq",0,10316,config));
        equal("cpuinfo",HChangerNio.select("/proc/cpuinfo",0,10316,config));
        equal("possible",HChangerNio.select("/sys/devices/system/cpu/possible",0,1010316,config));
        equal(null,HChangerNio.select("/proc/cpuinfo",0,1000,config));
        equal(null,HChangerNio.select("/proc/cpuinfo",0,0,config));
        for(int flag:new int[]{1,2,64,128,512,1024,65536,2097152})equal(null,HChangerNio.select("/proc/cpuinfo",flag,10316,config));
        equal(null,HChangerNio.select("/system/build.prop",0,10316,config));
        equal(null,HChangerNio.select("/sys/devices/system/cpu/cpu8/cpufreq/cpuinfo_max_freq",0,10316,config));
        equal(null,HChangerNio.select("/sys/devices/system/cpu/cpu07/cpufreq/cpuinfo_max_freq",0,10316,config));
        config.setProperty("battery.enabled","true");
        equal("battery-temp",HChangerNio.select("/sys/class/power_supply/battery/temp",0,10316,config));
        equal("battery-cycle_count",HChangerNio.select("/sys/class/power_supply/battery/cycle_count",0,10316,config));
        equal("battery-voltage_now",HChangerNio.select("/sys/class/power_supply/battery/voltage_now",0,1010316,config));
        equal("battery-charge_full_design",HChangerNio.select("/sys/class/power_supply/battery/charge_full_design",0,10316,config));
        equal(null,HChangerNio.select("/sys/class/power_supply/battery/temp",0,1000,config));
        equal(null,HChangerNio.select("/sys/class/power_supply/battery/current_now",0,10316,config));
        config.setProperty("battery.enabled","false");
        equal(null,HChangerNio.select("/sys/class/power_supply/battery/temp",0,10316,config));
        config.remove("battery.enabled");
        equal(null,HChangerNio.select("/sys/class/power_supply/battery/temp",0,10316,config));
        String b64Ssid=Base64.getEncoder().encodeToString("Nha_123".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        String b64Caps=Base64.getEncoder().encodeToString("[WPA2-PSK-CCMP][ESS]".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        String entry1="B4:EF:39:AA:BB:CC,-55,2412,"+b64Ssid+","+b64Caps;
        String entry2="5C:0A:5B:11:22:33,-78,5180,"+b64Ssid+","+b64Caps;
        equal(null,HChangerWifi.select(10316,config));
        config.setProperty("wifi.enabled","true");
        config.setProperty("wifi.scanList",entry1+";"+entry2);
        List<HChangerWifi.Entry> scan=HChangerWifi.select(10316,config);
        equal(2,scan==null?null:scan.size());
        equal("B4:EF:39:AA:BB:CC",scan.get(0).bssid);
        equal("Nha_123",scan.get(0).ssid);
        equal(-55,scan.get(0).level);
        equal(2412,scan.get(0).frequency);
        equal("[WPA2-PSK-CCMP][ESS]",scan.get(0).capabilities);
        equal(null,HChangerWifi.select(1000,config));
        config.setProperty("wifi.enabled","false");
        equal(null,HChangerWifi.select(10316,config));
        config.setProperty("wifi.enabled","true");
        config.setProperty("wifi.scanList","ZZ:ZZ:ZZ:ZZ:ZZ:ZZ,-55,2412,"+b64Ssid+","+b64Caps);
        equal(null,HChangerWifi.select(10316,config));
        config.setProperty("wifi.scanList","B4:EF:39:AA:BB:CC,5,2412,"+b64Ssid+","+b64Caps);
        equal(null,HChangerWifi.select(10316,config));
        config.remove("wifi.enabled");config.remove("wifi.scanList");
        equal("45002",HChangerTelephony.select("operator.numeric",10316,config));
        equal("KT",HChangerTelephony.select("operator.name",1010316,config));
        equal(null,HChangerTelephony.select("operator.numeric",1000,config));
        equal(null,HChangerTelephony.select("IMEI",10316,config));
        config.setProperty("sim.mode","physical");equal(null,HChangerTelephony.select("operator.numeric",10316,config));
        config.setProperty("sim.mode","virtual");config.setProperty("operator.numeric","invalid");
        equal(null,HChangerTelephony.select("operator.name",10316,config));
        config.setProperty("operator.numeric","45002");config.setProperty("cpu.enabled","false");
        equal(null,HChangerNio.select("/proc/cpuinfo",0,10316,config));
        config.setProperty("cpu.enabled","true");config.remove("generation");
        equal(null,HChangerNio.select("/proc/cpuinfo",0,10316,config));
        equal(null,HChangerTelephony.select("operator.numeric",10316,config));
        System.out.println("PASS "+checks+" host helper assertions; no device action");
    }
}
