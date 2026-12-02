package vn.local.otistx.platform;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.*;
/** Pure legacy CPU/SIM bytes; tag is compatibility metadata, never journal authority. */
public final class LegacyRuntimeProjectionCompiler {
    private static final String ROOT="etc/HChangerRuntime/";
    private LegacyRuntimeProjectionCompiler(){}
    public static Map<String,ProjectionArtifact.Payload> compile(Map<String,String> extended,Map<String,String> identity,String legacyRuntimeTagSha256){
        if(extended==null||identity==null)throw new IllegalArgumentException("runtime maps required");
        Map<String,String> ext=new LinkedHashMap<>(extended),id=new LinkedHashMap<>(identity);
        LegacyPropertiesProjectionCompiler.compile(ext,id,null);
        if(legacyRuntimeTagSha256==null||!legacyRuntimeTagSha256.matches("[0-9a-f]{64}"))throw new IllegalArgumentException("legacy runtime tag required");
        String enabled=ext.containsKey("cpu.enabled")?ext.get("cpu.enabled"):"false";
        if(!enabled.equals("true")&&!enabled.equals("false"))throw new IllegalArgumentException("CPU enabled boolean required");
        String mode=id.containsKey("operator.mode")?id.get("operator.mode"):id.containsKey("operator.numeric")?"virtual":"physical";
        if(!mode.equals("virtual")&&!mode.equals("physical"))throw new IllegalArgumentException("SIM mode required");
        Map<String,String> active=new TreeMap<>();active.put("schema","1");active.put("cpu.enabled",enabled);active.put("sim.mode",mode);active.put("generation",legacyRuntimeTagSha256);
        if(mode.equals("virtual")){String numeric=id.get("operator.numeric"),name=id.get("operator.name");if(numeric==null||!numeric.matches("[0-9]{5,6}")||name==null||name.length()>128)throw new IllegalArgumentException("virtual operator required");active.put("operator.numeric",numeric);active.put("operator.name",name);}
        Map<String,ProjectionArtifact.Payload> out=new LinkedHashMap<>();for(int i=0;i<32;i++)out.put(ROOT+"cpu"+i+"-maxfreq",ProjectionArtifact.Payload.absent());for(String name:new String[]{"cpuinfo","possible","present"})out.put(ROOT+name,ProjectionArtifact.Payload.absent());
        if(enabled.equals("true")){
            String count=ext.get("cpu.coreCount"),identities=ext.get("cpu.identities"),frequencies=ext.get("cpu.maxFrequenciesKHz");if(count==null||!count.matches("[0-9]+")||identities==null||frequencies==null)throw new IllegalArgumentException("CPU inputs required");
            BigInteger n=new BigInteger(count);if(n.compareTo(BigInteger.ONE)<0||n.compareTo(BigInteger.valueOf(32))>0)throw new IllegalArgumentException("core count1..32");int cores=n.intValue();String[] specs=identities.split(",",-1),freq=frequencies.split(",",-1);if(specs.length!=cores||freq.length!=cores)throw new IllegalArgumentException("CPU list count");active.put("cpu.coreCount",Integer.toString(cores));
            StringBuilder info=new StringBuilder();for(int i=0;i<cores;i++){
                if(!freq[i].matches("[0-9]{6,7}"))throw new IllegalArgumentException("frequency shape");int f=Integer.parseInt(freq[i]);if(f<100000||f>6000000)throw new IllegalArgumentException("frequency range");
                if(!specs[i].matches("[0-9a-fA-F]+:[0-9a-fA-F]+:[0-9]+:[0-9]+"))throw new IllegalArgumentException("CPU identity shape");String[] v=specs[i].split(":");
                info.append("processor\t: ").append(i).append("\nBogoMIPS\t: 52.00\nFeatures\t: fp asimd\nCPU implementer\t: 0x").append(new BigInteger(v[0],16).toString(16)).append("\nCPU architecture: 8\nCPU variant\t: 0x").append(new BigInteger(v[2]).toString(16)).append("\nCPU part\t: 0x").append(new BigInteger(v[1],16).toString(16)).append("\nCPU revision\t: ").append(new BigInteger(v[3]).toString()).append("\n\n");
                out.put(ROOT+"cpu"+i+"-maxfreq",write(freq[i]+"\n"));
            }
            out.put(ROOT+"cpuinfo",write(info.toString()));String topology=cores==1?"0\n":"0-"+(cores-1)+"\n";out.put(ROOT+"possible",write(topology));out.put(ROOT+"present",write(topology));
        }
        // Battery sysfs projection. Gated on the presence of battery.enabled so
        // profiles that never opt in stay byte-identical (and keep 36 artifacts).
        String battery=ext.get("battery.enabled");
        if(battery!=null){
            if(!battery.equals("true")&&!battery.equals("false"))throw new IllegalArgumentException("battery enabled boolean required");
            active.put("battery.enabled",battery);
            for(String leaf:new String[]{"battery-cycle_count","battery-temp","battery-voltage_now","battery-charge_full_design"})out.put(ROOT+leaf,ProjectionArtifact.Payload.absent());
            if(battery.equals("true")){
                long cycle=range(ext.get("battery.cycleCount"),0,5000,"battery.cycleCount");
                long temp=range(ext.get("battery.temperatureTenths"),150,550,"battery.temperatureTenths");
                long voltageMv=range(ext.get("battery.voltageMv"),3000,5000,"battery.voltageMv");
                long designMah=range(ext.get("battery.designCapacityMah"),500,10000,"battery.designCapacityMah");
                active.put("battery.cycleCount",Long.toString(cycle));active.put("battery.temperatureTenths",Long.toString(temp));
                active.put("battery.voltageMv",Long.toString(voltageMv));active.put("battery.designCapacityMah",Long.toString(designMah));
                // sysfs units: temp in tenths of °C, voltage_now in µV, charge_full_design in µAh.
                out.put(ROOT+"battery-cycle_count",write(cycle+"\n"));out.put(ROOT+"battery-temp",write(temp+"\n"));
                out.put(ROOT+"battery-voltage_now",write((voltageMv*1000L)+"\n"));out.put(ROOT+"battery-charge_full_design",write((designMah*1000L)+"\n"));
            }
        }
        // Wi-Fi scan fingerprint: a single scalar in the runtime config, served
        // by WifiService through android.util.HChangerWifi. No extra artifact file.
        String wifi=ext.get("wifi.enabled");
        if(wifi!=null){
            if(!wifi.equals("true")&&!wifi.equals("false"))throw new IllegalArgumentException("wifi enabled boolean required");
            active.put("wifi.enabled",wifi);
            if(wifi.equals("true")){
                String list=ext.get("wifi.scanList");
                if(list==null||list.isEmpty()||list.length()>4096)throw new IllegalArgumentException("wifi.scanList 1..4096 chars required");
                String[] entries=list.split(";",-1);
                if(entries.length<1||entries.length>8)throw new IllegalArgumentException("wifi.scanList 1..8 entries");
                for(String entry:entries)if(entry.split(",",-1).length!=5)throw new IllegalArgumentException("wifi.scanList entry shape");
                active.put("wifi.scanList",list);
            }
        }
        // Thermal zones: sysfs file projection mirroring battery. Zone type strings are
        // hardware ground truth supplied by the caller (captured from the real star2lte),
        // served to apps through sun.nio.fs.HChangerNio. Bytes mirror runtime_patch.payloads().
        String thermal=ext.get("thermal.enabled");
        if(thermal!=null){
            if(!thermal.equals("true")&&!thermal.equals("false"))throw new IllegalArgumentException("thermal enabled boolean required");
            active.put("thermal.enabled",thermal);
            if(thermal.equals("true")){
                String zones=ext.get("thermal.zones");
                if(zones==null||zones.isEmpty()||zones.length()>8192)throw new IllegalArgumentException("thermal.zones 1..8192 chars required");
                String[] zoneEntries=zones.split(";",-1);
                if(zoneEntries.length<1||zoneEntries.length>64)throw new IllegalArgumentException("thermal.zones 1..64 entries");
                for(int z=0;z<zoneEntries.length;z++){
                    String[] field=zoneEntries[z].split(",",-1);
                    if(field.length!=2)throw new IllegalArgumentException("thermal.zones entry shape");
                    String type;
                    try{type=new String(Base64.getDecoder().decode(field[0]),StandardCharsets.UTF_8);}
                    catch(IllegalArgumentException bad){throw new IllegalArgumentException("thermal.zones type base64");}
                    if(type.isEmpty()||type.length()>64)throw new IllegalArgumentException("thermal.zones type length");
                    for(int k=0;k<type.length();k++){char c=type.charAt(k);if(c=='\r'||c=='\n'||c==0)throw new IllegalArgumentException("thermal.zones type control char");}
                    if(!field[1].matches("-?[0-9]{1,7}"))throw new IllegalArgumentException("thermal.zones tempMilli shape");
                    long milli=Long.parseLong(field[1]);if(milli<-40000||milli>200000)throw new IllegalArgumentException("thermal.zones tempMilli range");
                    out.put(ROOT+"thermal-"+z+"-type",writeUtf8(type+"\n"));
                    out.put(ROOT+"thermal-"+z+"-temp",write(field[1]+"\n"));
                }
                active.put("thermal.zoneCount",Integer.toString(zoneEntries.length));
            }
        }
        // Sensor roster + Camera characteristics: single runtime scalars served by
        // android.util.HChangerSensor / HChangerCamera. Coarse shape only here (as Wi-Fi);
        // the Java-API consumer validates each field.
        for(String family:new String[]{"sensor","camera"}){
            int maxcount=family.equals("sensor")?64:8,nfields=family.equals("sensor")?8:11;
            String flag=ext.get(family+".enabled");
            if(flag==null)continue;
            if(!flag.equals("true")&&!flag.equals("false"))throw new IllegalArgumentException(family+" enabled boolean required");
            active.put(family+".enabled",flag);
            if(flag.equals("true")){
                String spec=ext.get(family+".list");
                if(spec==null||spec.isEmpty()||spec.length()>8192)throw new IllegalArgumentException(family+".list 1..8192 chars required");
                String[] items=spec.split(";",-1);
                if(items.length<1||items.length>maxcount)throw new IllegalArgumentException(family+".list entry count");
                for(String it:items)if(it.split(",",-1).length!=nfields)throw new IllegalArgumentException(family+".list entry shape");
                active.put(family+".list",spec);
            }
        }
        out.put(ROOT+"active.properties",write(properties(active)));return Collections.unmodifiableMap(out);
    }
    private static long range(String value,long low,long high,String field){if(value==null||!value.matches("[0-9]{1,7}"))throw new IllegalArgumentException(field+" integer required");long n=Long.parseLong(value);if(n<low||n>high)throw new IllegalArgumentException(field+" out of range");return n;}
    private static ProjectionArtifact.Payload write(String value){byte[] bytes=value.getBytes(StandardCharsets.US_ASCII);if(bytes.length>1048576)throw new IllegalArgumentException("payload byte budget");return ProjectionArtifact.Payload.write(bytes);}
    private static ProjectionArtifact.Payload writeUtf8(String value){byte[] bytes=value.getBytes(StandardCharsets.UTF_8);if(bytes.length>1048576)throw new IllegalArgumentException("payload byte budget");return ProjectionArtifact.Payload.write(bytes);}
    private static String properties(Map<String,String> values){StringBuilder out=new StringBuilder();for(Map.Entry<String,String> e:values.entrySet())out.append(escape(e.getKey())).append('=').append(escape(e.getValue())).append('\n');return out.toString();}
    private static String escape(String text){StringBuilder b=new StringBuilder();for(int i=0;i<text.length();i++){char c=text.charAt(i);if(c=='\\')b.append("\\\\");else if(c=='\t')b.append("\\t");else if(c=='='||c==':'||(i==0&&c==' '))b.append('\\').append(c);else if(c>=32&&c<=126)b.append(c);else{b.append("\\u");String h=Integer.toHexString(c);for(int j=h.length();j<4;j++)b.append('0');b.append(h);}}return b.toString();}
}
