from pathlib import Path
import subprocess,os,zipfile
root=Path(__file__).resolve().parents[1];out=root/'build/acceptance-fixture';out.mkdir(exist_ok=True)
sdk=Path.home()/'AppData/Local/Android/Sdk';jdk=Path('C:/Program Files/BellSoft/LibericaJDK-11-Full');tools=sorted((sdk/'build-tools').glob('*'),key=lambda p:tuple(int(x) for x in p.name.split('.') if x.isdigit()))[-1];android=sorted((sdk/'platforms').glob('android-*/android.jar'),key=lambda p:tuple(int(x) for x in p.parent.name.split('-')[-1].split('.')))[-1]
env=dict(os.environ,JAVA_HOME=str(jdk))
def run(exe,*args):subprocess.run([str(exe),*map(str,args)],check=True,env=env)
source=out/'MainActivity.java';source.write_text('''package vn.local.hchanger.acceptance;
import android.app.Activity;import android.os.Bundle;import android.widget.TextView;import android.database.sqlite.SQLiteDatabase;
public class MainActivity extends Activity {
 public void onCreate(Bundle b){super.onCreate(b);try{
 getSharedPreferences("acceptance",0).edit().putString("status","OPENED").commit();
 SQLiteDatabase db=openOrCreateDatabase("known.db",0,null);db.execSQL("CREATE TABLE IF NOT EXISTS sample(value TEXT)");db.close();
 TextView v=new TextView(this);v.setText("HChanger acceptance fixture\\n"+getPackageName()+"\\nApp opened successfully");v.setTextSize(22);setContentView(v);
 }catch(Exception e){throw new RuntimeException(e);}}
}''',encoding='utf-8')
for name in ('classes','dex'):(out/name).mkdir(exist_ok=True)
run(jdk/'bin/javac.exe','-encoding','UTF-8','--release','8','-classpath',android,'-d',out/'classes',source)
run(jdk/'bin/java.exe','-cp',tools/'lib/d8.jar','com.android.tools.r8.D8','--min-api','29','--lib',android,'--output',out/'dex',*list((out/'classes').rglob('*.class')))
for package,name,split in [('vn.local.hchanger.acceptance','base',False),('vn.local.hchanger.acceptance','split',True),('vn.local.hchanger.uidholder','holder',False)]:
 manifest=out/(name+'.xml')
 application='<application android:hasCode="false" />' if split else '<application android:label="HChanger QA fixture" android:debuggable="true" android:allowBackup="false"><activity android:name="vn.local.hchanger.acceptance.MainActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application>'
 manifest.write_text('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="'+package+'" android:versionCode="1" android:versionName="1"'+(' split="config.en"' if split else '')+'><uses-sdk android:minSdkVersion="29" android:targetSdkVersion="32"/>'+application+'</manifest>')
 run(tools/'aapt2.exe','link','-I',android,'--manifest',manifest,'-o',out/(name+'-unsigned.apk'))
 if not split:
  with zipfile.ZipFile(out/(name+'-unsigned.apk'),'a',zipfile.ZIP_DEFLATED) as z:z.write(out/'dex/classes.dex','classes.dex')
 run(tools/'zipalign.exe','-f','4',out/(name+'-unsigned.apk'),out/(name+'-aligned.apk'))
 run(tools/'apksigner.bat','sign','--ks',root/'probe/debug.keystore','--ks-pass','pass:android','--key-pass','pass:android','--out',out/(name+'.apk'),out/(name+'-aligned.apk'))
 run(tools/'apksigner.bat','verify',out/(name+'.apk'))
print('Fixture: base + config.en split + UID holder, local-only and no permissions')
