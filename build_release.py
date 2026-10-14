from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile

root=Path(__file__).resolve().parent
name='HChanger-S9-v0.3.1-preview'
release=root/'dist'/name
if release.exists():raise SystemExit('Release đã tồn tại; không ghi đè')
if '--package-only' not in sys.argv:
    build_env=os.environ.copy()
    build_env['PATH']=os.pathsep.join([str(Path(sys.base_prefix)),str(Path(sys.base_prefix)/'Scripts'),'C:/Windows/System32','C:/Windows'])
    subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--clean','--windowed','--onedir',
                    '--name','HChanger','--paths',str(root/'src'),'--distpath',str(root/'build/exe'),
                    '--workpath',str(root/'build/pyinstaller'),'--specpath',str(root/'build'),str(root/'launch.py')],check=True,env=build_env)
shutil.copytree(root/'build/exe/HChanger',release)
shutil.copytree(root/'data',release/'data')
shutil.copytree(root/'profiles',release/'profiles')
shutil.copytree(root/'docs',release/'docs')
shutil.copy2(root/'README.md',release/'README.md')
files=[]
for p in sorted(release.rglob('*')):
 if p.is_file():
  h=hashlib.sha256()
  with p.open('rb') as s:
   for chunk in iter(lambda:s.read(1048576),b''):h.update(chunk)
  files.append({'path':p.relative_to(release).as_posix(),'sha256':h.hexdigest(),'bytes':p.stat().st_size})
(release/'SHA256SUMS.json').write_text(json.dumps({'files':files},indent=2),encoding='utf-8')
with zipfile.ZipFile(root/'dist'/(name+'.zip'),'w',zipfile.ZIP_DEFLATED) as z:
 for p in release.rglob('*'):
  if p.is_file():z.write(p,p.relative_to(release.parent))
print(release)
