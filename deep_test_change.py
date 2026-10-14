"""12 model ChangeInfo runs, original collector after every change, final rollback."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import json,copy,subprocess,html,collections,time,os
from s9tool.service import Service
from s9tool.queue import Job
from s9tool.profile import validate,randomize
from s9tool.catalog import import_catalog
from s9tool.storage import write_json,sha256

ROOT=Path(__file__).resolve().parent
RUN=Path((ROOT/'build/current-deep-session.txt').read_text(encoding='utf-8'))
SESSION=json.loads((RUN/'session.json').read_text(encoding='utf-8'))
SERIAL=SESSION['serial'];COLLECTOR=Path(SESSION['collector_script']);COLLECTROOT=Path(SESSION['collector_root'])
service=Service(ROOT/'data/adb/adb.exe',RUN/'Backups',ROOT/'data/probe/S9Probe.apk',lambda msg:print(msg,flush=True))
summary={'serial':SERIAL,'planned':12,'status':'in-progress','cases':[],'baseline_collector':str(next((COLLECTROOT/'BaoCao-May').glob('*/COMPARISON.json')).parent),'restored':False}

def save():
    write_json(RUN/'SUMMARY.json',summary)
    rows=[]
    for case in summary['cases']:
        report=Path(case['collector'])/'BAO-CAO.html' if case.get('collector') else None
        link='<a href="'+html.escape(report.relative_to(RUN).as_posix())+'">Báo cáo collector</a>' if report else 'Chưa có'
        rows.append('<tr><td>'+str(case['number'])+'</td><td>'+html.escape(case['model'])+'</td><td>'+html.escape(case['status'])+'</td><td>'+str(case.get('counts',{}))+'</td><td>'+link+'</td></tr>')
    page='<!doctype html><meta charset="utf-8"><title>12 lần ChangeInfo</title><style>body{font:15px Segoe UI;margin:30px;color:#17212b}table{border-collapse:collapse;width:100%}th,td{padding:12px;border-bottom:1px solid #ddd;text-align:left}pre{white-space:pre-wrap}</style><h1>Kiểm thử 12 model trên S9</h1><p>Serial: '+SERIAL+' | Trạng thái: '+html.escape(summary['status'])+' | Đã khôi phục: '+str(summary['restored'])+'</p><p>Các phép đo là API app; không đổi phần cứng S9 hoặc xác nhận attestation. Android/API/fingerprint gốc được giữ. Manufacturer dùng nhãn brand làm metadata QA.</p><table><tr><th>Lượt</th><th>Model</th><th>Kết quả</th><th>Đối chiếu</th><th>Bằng chứng</th></tr>'+''.join(rows)+'</table><p><a href="SUMMARY.json">JSON đầy đủ</a></p>'
    (RUN/'BAO-CAO-TONG-HOP.html').write_text(page,encoding='utf-8')

def collect(label):
    before=set((COLLECTROOT/'BaoCao-May').glob('*/COMPARISON.json'))
    log=RUN/(label+'-collector.log')
    print('COLLECTOR START '+label,flush=True)
    collector_env=os.environ.copy();collector_env['PSModulePath']='C:/Windows/System32/WindowsPowerShell/v1.0/Modules;C:/Program Files/WindowsPowerShell/Modules'
    with log.open('wb') as stream:
        code=subprocess.run(['C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(COLLECTOR),'-Root',str(COLLECTROOT),'-Serial',SERIAL,'-NoPause'],stdout=stream,stderr=subprocess.STDOUT,timeout=900,env=collector_env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).returncode
    added=set((COLLECTROOT/'BaoCao-May').glob('*/COMPARISON.json'))-before
    if len(added)!=1:raise RuntimeError('Collector không tạo đúng một báo cáo; log '+str(log))
    path=added.pop();d=json.loads(path.read_text(encoding='utf-8-sig'))
    if d['serialAtCollection']!=SERIAL:raise RuntimeError('Collector sai serial')
    print('COLLECTOR END '+label+' '+str(path.parent),flush=True)
    return path.parent,d,code

catalog=import_catalog(ROOT.parent/'Pchanger-S9-Chay-Thu/Pchanger-4.4-Extended/Pchanger-4.4-Extended.jar')
write_json(ROOT/'user-catalog.json',catalog)
choices=[('samsung','SM-G960F'),('samsung','SM-G973F'),('samsung','SM-G991B'),('samsung','SM-A125F'),('google','Pixel 6'),('google','Pixel 7'),('google','Pixel 8'),('Xiaomi','2107113SG'),('Xiaomi','2201122G'),('OnePlus','AC2001'),('OnePlus','CPH2449'),('OPPO','CPH2001')]
selected=[]
for brand,model in choices:
    candidates=[p for p in catalog if p['extended']['hardware.brand']==brand and p['extended']['hardware.model']==model and all(p['extended'].get(key)=='true' for key in ['kernel.enabled','display.enabled','memory.enabled','cpu.enabled'])]
    if not candidates:raise RuntimeError('Không có hồ sơ đầy đủ: '+brand+' '+model)
    selected.append(copy.deepcopy(candidates[0]))
service.adb.inspect(SERIAL)
fingerprint=service.adb.prop(SERIAL,'ro.build.fingerprint')
for i,p in enumerate(selected,1):
    ext=p['extended'];p['build']={'brand':ext['hardware.brand'],'manufacturer':ext['hardware.brand'],'model':ext['hardware.model'],'product':ext['hardware.product'],'device':ext['hardware.product'],'fingerprint':fingerprint}
    p['source']+='; QA: manufacturer uses brand label; API/fingerprint retain source S9; not OEM authenticity certification'
    ext.update({'install.enabled':'true','install.perPackage':'false','install.minDays':'7','install.maxDays':'21','gps.enabled':'true','gps.latitude':str(10.5+i*0.01),'gps.longitude':str(106.5+i*0.01),'gps.altitude':'0','gps.speed':'0','gps.bearing':'0','gps.accuracy':'10','gps.verticalAccuracy':'10','gps.speedAccuracy':'1','gps.bearingAccuracy':'1','step.enabled':'true' if i in (4,8,12) else 'false','step.shared':'true','step.base':str(1000+i*100),'step.perSecond':'1','kernel.uptimeBaseMillis':str(i*60000)})
    selected[i-1]=randomize(validate(p),seed=2026101400+i)
write_json(RUN/'PLANNED-PROFILES.json',selected)
original=None
save()
try:
    original=service.execute(Job(SERIAL,'profile-backup',{}));summary['original_snapshot']=str(original);save()
    for i,p in enumerate(selected,1):
        case_dir=RUN/f'{i:02d}-{p["extended"]["hardware.model"].replace("/","_").replace(" ","_")}';case_dir.mkdir()
        write_json(case_dir/'requested-profile.json',p)
        result={'number':i,'model':p['name'],'status':'running','profile':str(case_dir/'requested-profile.json')};summary['cases'].append(result);save()
        print(f'CASE {i}/12 '+p['name'],flush=True)
        before_reports=set((service.store.root/SERIAL).glob('report-*'))
        try:result['change']=service.execute(Job(SERIAL,'change',{'profile':p,'packages':[]}))
        except Exception as exc:
            result['change_error']=str(exc)
            info=service.adb.inspect(SERIAL)
            if info['twrp'] or service.adb.prop(SERIAL,'sys.boot_completed')!='1':raise
        reports=set((service.store.root/SERIAL).glob('report-*'))-before_reports
        if reports:
            path=max(reports,key=lambda x:x.stat().st_mtime);result['own_probe']=str(path)
            own=json.loads((path/'report.json').read_text(encoding='utf-8'));result['own_probe_checks']=own['checks'];result['own_probe_status']=own['status']
            if own['cleanup']!='removed':raise RuntimeError('Probe chưa dọn xong')
        folder,d,code=collect(f'{i:02d}')
        result['collector']=str(folder);result['collector_exit']=code
        result['counts']=dict(collections.Counter(c['status'] for c in d.get('extendedVerification',[])))
        result['different']=[c for c in d.get('extendedVerification',[]) if c['status']=='different']
        result['unverified']=[c for c in d.get('extendedVerification',[]) if c['status']=='unverified']
        result['rom']=d.get('romComparison',{});result['boot']=d.get('bootAssessment',{})
        result['collector_samples']=d['appSamples'];result['cleanup']=d['cleanupStatus']
        applied=d.get('app',{}).get('extendedProfile',{})
        result['configuration_matches']=isinstance(applied,dict) and all(str(applied.get(k))==v for k,v in p['extended'].items())
        result['status']='different' if result['different'] or result.get('change_error') else 'verified-with-gaps' if result['unverified'] else 'verified'
        if not result['configuration_matches']:result['status']='configuration-mismatch'
        write_json(case_dir/'result.json',result);save()
        if code or d['appSamples']!=2 or d['cleanupStatus']!='removed' or d.get('romComparison',{}).get('status')!='match' or d.get('bootAssessment',{}).get('systemServerRestartObserved'):
            raise RuntimeError('Collector/boot/cleanup/ROM không ổn định; dừng chuỗi')
        if (RUN/'STOP-AFTER-CURRENT').exists():summary['status']='stopped-by-request';break
    else:summary['status']='12-runs-finished'
except Exception as exc:
    summary['status']='stopped';summary['error']=str(exc);print('DEEP TEST STOP '+str(exc),flush=True)
finally:
    if original:
        try:
            service.execute(Job(SERIAL,'profile-restore',{'folder':str(original)}));summary['restored']=True
            folder,d,code=collect('99-restored');summary['final_collector']=str(folder);summary['final_collector_status']={'code':code,'samples':d['appSamples'],'cleanup':d['cleanupStatus'],'rom':d.get('romComparison',{}).get('status')}
            service.adb.android(SERIAL,reboot=False,timeout=60)
        except Exception as exc:
            if summary['restored']:summary['final_collector_error']=str(exc)
            else:summary['restore_error']=str(exc)
    save();print('FINAL SUMMARY '+str(RUN/'BAO-CAO-TONG-HOP.html'),flush=True)
