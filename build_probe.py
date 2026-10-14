"""Compile an independent Java probe using the user's existing Android SDK."""
from pathlib import Path
import os
import subprocess
import zipfile

root = Path(__file__).resolve().parent
sdk = Path(os.environ.get('ANDROID_HOME', str(Path.home()/'AppData/Local/Android/Sdk')))
jdk = Path(os.environ.get('JAVA_HOME', r'C:\Program Files\BellSoft\LibericaJDK-11-Full'))
tools = sorted((sdk/'build-tools').glob('*'), key=lambda p: [int(x) if x.isdigit() else 0 for x in p.name.split('.')])[-1]
android = sorted((sdk/'platforms').glob('android-*/android.jar'), key=lambda p:tuple(int(x) for x in p.parent.name.split('-')[-1].split('.')))[-1]
build = root/'probe/build'; output = root/'data/probe'
for name in ('classes','dex'): (build/name).mkdir(parents=True,exist_ok=True)
output.mkdir(parents=True,exist_ok=True)
env = dict(os.environ, JAVA_HOME=str(jdk))
def run(exe,*args):
    subprocess.run([str(exe),*map(str,args)], check=True,env=env)
run(tools/'aapt2.exe','link','-I',android,'--manifest',root/'probe/AndroidManifest.xml','-o',build/'base.apk')
run(jdk/'bin/javac.exe','-encoding','UTF-8','--release','8','-classpath',android,'-d',build/'classes',root/'probe/src/vn/local/s9probe/MainActivity.java')
run(jdk/'bin/java.exe','-cp',tools/'lib/d8.jar','com.android.tools.r8.D8','--min-api','29','--lib',android,'--output',build/'dex',*list((build/'classes').rglob('*.class')))
with zipfile.ZipFile(build/'base.apk','a',zipfile.ZIP_DEFLATED) as z:z.write(build/'dex/classes.dex','classes.dex')
run(tools/'zipalign.exe','-f','4',build/'base.apk',build/'aligned.apk')
key=root/'probe/debug.keystore'
if not key.exists():run(jdk/'bin/keytool.exe','-genkeypair','-keystore',key,'-storepass','android','-keypass','android','-alias','s9tool','-keyalg','RSA','-keysize','2048','-validity','10000','-dname','CN=S9 Tool Local QA')
run(tools/'apksigner.bat','sign','--ks',key,'--ks-pass','pass:android','--key-pass','pass:android','--out',output/'S9Probe.apk',build/'aligned.apk')
run(tools/'apksigner.bat','verify','--verbose',output/'S9Probe.apk')
print(output/'S9Probe.apk')
