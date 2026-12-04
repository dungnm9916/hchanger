"""Isolated policy/linkage check. No ROM update, reboot, APK or profile install."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid
import zipfile
from runtime_dex import Dex

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--adb',required=True,type=Path);parser.add_argument('--serial',required=True)
args=parser.parse_args()
if not re.fullmatch('[A-Za-z0-9_.-]{1,128}',args.serial):raise ValueError('Invalid serial')
qa=ROOT/'build/runtime-qa/runtime-qa.jar'
with zipfile.ZipFile(qa) as archive:dex=Dex(archive.read('classes.dex'))
classes={dex.types[dex.u32(dex.u32(100)+32*i)] for i in range(dex.u32(96))}
assert classes=={'Landroid/util/HChangerTelephony;','Lsun/nio/fs/HChangerNio;',
                 'Lvn/local/runtimeqa/RuntimeHelpersTest;'},'QA must not contain replacement platform classes'
def run(*command,check=True):
    result=subprocess.run([str(args.adb),'-s',args.serial,*command],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=45)
    if check and result.returncode:raise RuntimeError(result.stdout+'\n'+result.stderr)
    return result
assert run('shell','getprop','ro.build.version.sdk').stdout.strip()=='32','Only API 32 is supported'
boot=run('shell','printenv','BOOTCLASSPATH').stdout.strip()
if not boot or any(not re.fullmatch(r'/(?:apex|system)/[A-Za-z0-9_./@-]+\.jar',entry) for entry in boot.split(':')):
    raise ValueError('Unexpected BOOTCLASSPATH; no process launched')
remote='/data/local/tmp/hchanger-runtimeqa-'+uuid.uuid4().hex+'.jar'
run('shell','test','!','-e',remote)
try:
    run('push',str(qa),remote)
    result=run('shell','dalvikvm','-Xverify:all','-Xbootclasspath:'+boot+':'+remote,
               '-cp',remote,'vn.local.runtimeqa.RuntimeHelpersTest',check=False)
    cleanup=None
finally:
    removed=run('shell','rm','-f',remote,check=False)
    cleanup=removed.returncode==0
receipt={'serial':args.serial,'qa_sha256':hashlib.sha256(qa.read_bytes()).hexdigest(),
         'exit_code':result.returncode,'stdout':result.stdout,'stderr':result.stderr,
         'temporary_file_removed':cleanup,'boot_libraries_replaced':False,'rebooted':False,
         'profile_changed':False,'full_change_acceptance':'pending'}
receipt['status']='passed' if result.returncode==0 and re.search(r'PASS [1-9][0-9]* host helper assertions',result.stdout) and cleanup else 'failed'
(ROOT/'build/runtime-device-policy.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({**receipt,'stderr':receipt['stderr'][:1800]},ensure_ascii=False,indent=2))
if receipt['status']!='passed':sys.exit(1)
