package vn.local.otistx.platform;
import java.nio.charset.StandardCharsets;
import java.util.*;
/** Exact legacy three-file encoding fragment; semantic validation and authority are upstream. */
public final class LegacyPropertiesProjectionCompiler {
    private static final Set<String> EXTENDED=Collections.unmodifiableSet(new HashSet<>(Arrays.asList("battery.cycleCount","battery.designCapacityMah","battery.enabled","battery.temperatureTenths","battery.voltageMv","cpu.coreCount","cpu.enabled","cpu.frequencyAvailable","cpu.identities","cpu.maxFrequenciesKHz","cpu.procAvailable","cpu.referenceStatus","cpu.source","cpu.sourceSha256","createdMillis","display.dpi","display.enabled","display.height","display.width","gps.accuracy","gps.altitude","gps.bearing","gps.bearingAccuracy","gps.enabled","gps.latitude","gps.longitude","gps.province","gps.speed","gps.speedAccuracy","gps.verticalAccuracy","hardware.bound","hardware.brand","hardware.gpu.renderer","hardware.gpu.vendor","hardware.gpu.version","hardware.model","hardware.preview","hardware.product","install.enabled","install.firstMillis","install.maxDays","install.minDays","install.perPackage","install.updateMillis","kernel.builder","kernel.enabled","kernel.legacyEnabled","kernel.release","kernel.releaseOnly","kernel.uptimeBaseMillis","kernel.version","memory.enabled","memory.reference","memory.totalBytes","revision","step.base","step.enabled","step.perSecond","step.shared","wifi.enabled","wifi.scanList","camera.enabled","camera.list","sensor.enabled","sensor.list","thermal.enabled","thermal.zones")));
    private static final Set<String> IDENTITY=Collections.unmodifiableSet(new HashSet<>(Arrays.asList("gpu.renderer","gpu.vendor","gpu.version","model","operator.mode","operator.name","operator.numeric","platform","sensor.samsungMetadata","soc.manufacturer")));
    private LegacyPropertiesProjectionCompiler(){}
    public static Map<String,ProjectionArtifact.Payload> compile(Map<String,String> extended,Map<String,String> identity,String buildModel){
        Map<String,String> ext=copy(extended,EXTENDED,0,4096),id=copy(identity,IDENTITY,1,512);
        if(buildModel!=null){validate(buildModel,0,512);if(!buildModel.isEmpty())id.put("model",buildModel);}
        Map<String,String> e=new TreeMap<>();e.put("schema","1");e.put("revision","s9tool");e.putAll(ext);
        Map<String,String> i=new TreeMap<>();i.put("schema","1");i.putAll(id);
        byte[] bytes=properties(e);Map<String,ProjectionArtifact.Payload> out=new LinkedHashMap<>();
        out.put("Utils/PchangerExtra.properties",ProjectionArtifact.Payload.write(bytes));
        out.put("etc/PchangerExtra.properties",ProjectionArtifact.Payload.write(bytes));
        out.put("etc/PchangerIdentity.properties",ProjectionArtifact.Payload.write(properties(i)));
        return Collections.unmodifiableMap(out);
    }
    private static Map<String,String> copy(Map<String,String> input,Set<String> allowed,int min,int max){
        if(input==null)throw new IllegalArgumentException("map required");Map<String,String> result=new TreeMap<>();
        for(Map.Entry<?,?> e:input.entrySet()){if(!(e.getKey() instanceof String)||!allowed.contains(e.getKey())||!(e.getValue() instanceof String))throw new IllegalArgumentException("unknown key or nonstring value");String value=(String)e.getValue();validate(value,min,max);result.put((String)e.getKey(),value);}return result;
    }
    private static void validate(String s,int min,int max){int count=0;for(int i=0;i<s.length();i++){char c=s.charAt(i);if(c==0||c=='\r'||c=='\n')throw new IllegalArgumentException("single non-NUL line required");if(Character.isHighSurrogate(c)){if(i+1>=s.length()||!Character.isLowSurrogate(s.charAt(i+1)))throw new IllegalArgumentException("malformed Unicode");i++;}else if(Character.isLowSurrogate(c))throw new IllegalArgumentException("malformed Unicode");if(++count>max)throw new IllegalArgumentException("scalar budget");}if(count<min)throw new IllegalArgumentException("empty identity");}
    private static String escape(String s,boolean value){StringBuilder b=new StringBuilder();for(int n=0;n<s.length();n++){int c=s.charAt(n);if(c==' '&&n==0&&value)b.append("\\ ");else if(c=='\\')b.append("\\\\");else if(c=='\t')b.append("\\t");else if(c=='='||c==':')b.append('\\').append((char)c);else if(c>=32&&c<=126)b.append((char)c);else{b.append("\\u");String hex=Integer.toHexString(c);for(int k=hex.length();k<4;k++)b.append('0');b.append(hex);}}return b.toString();}
    static byte[] properties(Map<String,String> map){StringBuilder b=new StringBuilder();for(Map.Entry<String,String> e:map.entrySet())b.append(escape(e.getKey(),false)).append('=').append(escape(e.getValue(),true)).append('\n');return b.toString().getBytes(StandardCharsets.US_ASCII);}
}
