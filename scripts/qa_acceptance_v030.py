"""One real S9 acceptance; Qt events, collector, own split fixture. No partition writes."""
import os,sys,json,ast,time,shutil,subprocess
from pathlib import Path
from datetime import datetime
from unittest.mock import patch
from PySide6.QtCore import Qt,QTimer,QPoint
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication,QMessageBox,QPushButton,QCheckBox,QMenu,QDialog,QDialogButtonBox
from PySide6.QtTest import QTest
from s9tool.gui import Window
from s9tool.storage import write_json,sha256
sys.stdout.reconfigure(encoding='utf-8');sys.stderr.reconfigure(encoding='utf-8')
ROOT=Path(__file__).resolve().parents[1];SERIAL=os.environ['HCHANGER_TEST_SERIAL'];PACKAGE='vn.local.hchanger.acceptance';HOLDER='vn.local.hchanger.uidholder'
RUN=ROOT/'Acceptance'/datetime.now().strftime('%Y%m%d-%H%M%S');RUN.mkdir(parents=True)
(ROOT/'build/current-acceptance-session.txt').write_text(str(RUN),encoding='utf-8')
COLROOT=RUN/'collector-root';shutil.copytree(ROOT/'data/adb',COLROOT/'data/adb')
COLSCRIPT=Path(os.environ['HCHANGER_COLLECTOR_SCRIPT'])
state={'version':'0.3.0','status':'running','serial':SERIAL,'steps':[],'collectors':{},'method':'Qt QTest events on HChanger Window/Worker, including visible device icons and menu actions; initial test APK/markers set up through ADB. Not external mouse automation of packaged EXE.','scope':'Own split fixture and UID holder; profile changes restored to original; Boot backup only in this script; no system partition restore.'}
def save():write_json(RUN/'QA-STATE.json',state)
def say(m):print(m,flush=True);state['current']=m;save()
app=QApplication([])
for f in ['segoeui.ttf','segoeuib.ttf']:QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f)
w=Window();w.backup_root.setText(str(RUN/'Backups'));w.show();app.processEvents();errors=[];w.failure=lambda e:errors.append(str(e));adb=w.service().adb
pending_menu=None
def modal_clicks():
 global pending_menu
 for top in QApplication.topLevelWidgets():
  if isinstance(top,QMessageBox) and top.isVisible():
   yes=top.button(QMessageBox.StandardButton.Yes)
   if yes:QTest.mouseClick(yes,Qt.MouseButton.LeftButton)
  elif isinstance(top,QMenu) and top.isVisible() and pending_menu:
   action=next((a for a in top.actions() if a.text()==pending_menu),None)
   if action:
    pending_menu=None;QTimer.singleShot(0,lambda menu=top,item=action:QTest.mouseClick(menu,Qt.MouseButton.LeftButton,pos=menu.actionGeometry(item).center()))
  elif isinstance(top,QDialog) and top.isVisible() and top.windowTitle()=='Cài APK từ backup':
   box=top.findChild(QDialogButtonBox)
   if box:QTest.mouseClick(box.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
modal=QTimer();modal.timeout.connect(modal_clicks);modal.start(100)
def click(b):
 app.processEvents();assert b.isEnabled(),b.objectName()+' disabled';QTest.mouseClick(b,Qt.MouseButton.LeftButton,pos=QPoint(10,b.height()//2) if isinstance(b,QCheckBox) else b.rect().center());app.processEvents()
def invoke(key):
 b=w.controls[key]
 if b.isVisible():click(b);return
 pair=next(((a,c) for a,c in w.menu_controls if c is b),None)
 assert pair,key+' not exposed through menu'
 action=pair[0];menu=action.parent();menu.popup(w.mapToGlobal(QPoint(460,75)));app.processEvents()
 QTest.mouseClick(menu,Qt.MouseButton.LeftButton,pos=menu.actionGeometry(action).center());app.processEvents()
def wait_worker(label,allow_failure=False,timeout=1100):
 start=time.monotonic();last=start
 while w.worker and w.worker.isRunning():
  QTest.qWait(200)
  if time.monotonic()-last>30:
   print('RUNNING '+label+' '+(w.log.toPlainText().splitlines() or [''])[-1][-220:],flush=True);last=time.monotonic()
  if time.monotonic()-start>timeout:raise RuntimeError('Timeout '+label+'; no forced interruption of writes')
 QTest.qWait(400);app.processEvents();r=w.queue.results[-1];state['steps'].append({'label':label,**r});save()
 if not allow_failure:assert r['status']=='complete',(r,errors)
 say(r['status'].upper()+' '+label);return r

def action(key,label,allow_failure=False):
 n=len(w.queue.jobs);invoke(key);assert len(w.queue.jobs)==n+1,(key,errors);invoke('run');return wait_worker(label,allow_failure)
def select_backup(folder):
 w.tabs.setCurrentIndex(1);invoke('refresh_backups')
 for row in range(w.backups.rowCount()):
  if Path(w.backups.item(row,8).text())==Path(folder):
   w.backups.selectRow(row);app.processEvents();return
 raise RuntimeError('Backup absent '+str(folder))
def context(text,label):
 global pending_menu
 pending_menu=text
 p=w.backups.visualItemRect(w.backups.item(w.backups.currentRow(),0)).center()
 w.backups.customContextMenuRequested.emit(p);app.processEvents()
 assert w.worker is not None and (w.worker.isRunning() or w.queue.results),('context did not dispatch',text,errors)
 return wait_worker(label)
def collect(label):
 say('COLLECTOR '+label);before=set((COLROOT/'BaoCao-May').glob('*/COMPARISON.json'));env=os.environ.copy();env['PSModulePath']='C:/Windows/System32/WindowsPowerShell/v1.0/Modules;C:/Program Files/WindowsPowerShell/Modules'
 with (RUN/(label+'-collector.log')).open('wb') as stream:
  proc=subprocess.Popen(['C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(COLSCRIPT),'-Root',str(COLROOT),'-Serial',SERIAL,'-NoPause'],stdout=stream,stderr=subprocess.STDOUT,env=env,creationflags=subprocess.CREATE_NO_WINDOW);start=time.monotonic();last=start
  while proc.poll() is None:
   QTest.qWait(250)
   if time.monotonic()-last>30:print('RUNNING collector '+label,flush=True);last=time.monotonic()
   if time.monotonic()-start>900:raise RuntimeError('Collector timeout')
 added=set((COLROOT/'BaoCao-May').glob('*/COMPARISON.json'))-before;assert len(added)==1,(proc.returncode,added)
 p=added.pop();d=json.loads(p.read_text(encoding='utf-8-sig'));assert proc.returncode==0 and d['appSamples']==2 and d['cleanupStatus']=='removed'
 state['collectors'][label]=str(p.parent);save();say('PASS collector '+label)
def parse_result(result):return ast.literal_eval(result['result'])
def marker(value):
 adb.shell(SERIAL,'run-as '+PACKAGE+' sh -c "mkdir -p files; echo '+value+' > files/known-ce.txt"')
 adb.shell(SERIAL,'run-as '+PACKAGE+' sh -c "mkdir -p /data/user_de/0/'+PACKAGE+'/files; echo DE_'+value+' > /data/user_de/0/'+PACKAGE+'/files/known-de.txt"')
def read_markers():return {'ce':adb.shell(SERIAL,'run-as '+PACKAGE+' cat files/known-ce.txt'),'de':adb.shell(SERIAL,'run-as '+PACKAGE+' cat /data/user_de/0/'+PACKAGE+'/files/known-de.txt')}
original=None;owned=set()
try:
 invoke('refresh_devices');assert w.devices.rowCount()==1 and w.devices.item(0,1).text()==SERIAL
 click(w.findChild(QCheckBox,'select_'+SERIAL));assert w.selected()==[SERIAL]
 for package in (PACKAGE,HOLDER,'vn.local.s9probe','com.pchanger.audit'):
  assert not adb.shell(SERIAL,'pm path '+package,check=False),'Pre-existing test package preserved: '+package
 collect('01-before');action('verify','GUI đo thông tin ban đầu')
 original=action('backup_profile','GUI backup hồ sơ gốc')['result'];state['original_snapshot']=original;save()
 # Three actual changes: an explicit VN carrier first, then two independent Random profiles.
 for round in range(3):
  w.tabs.setCurrentIndex(0)
  if round==0:
   i=next(i for i in range(w.catalog.count()) if w.catalog.itemData(i).get('build',{}).get('model')=='Pixel 6');w.catalog.setCurrentIndex(i)
   w.country_combo.setCurrentIndex(1);w.country_selected()
   i=next(i for i in range(1,w.sim_combo.count()) if w.sim_combo.itemData(i)['numeric']=='45204');w.sim_combo.setCurrentIndex(i);w.sim_selected()
  else:
   for check in (w.random_brand,w.random_model_choice,w.random_country,w.random_sim):
    if not check.isChecked():click(check)
  before_n=len(w.queue.results)
  click(w.findChild(QPushButton,'device_change_'+SERIAL))
  assert w.worker is not None and (w.worker.isRunning() or len(w.queue.results)>before_n),(errors,'change icon no dispatch')
  result=wait_worker('GUI ChangeInfo lượt '+str(round+1),allow_failure=True)
  # Capture requested profile from durable queue journal, including Random previews.
  journal=json.loads(w.queue.journal.read_text(encoding='utf-8'))
  checks=list((RUN/'Backups'/SERIAL).glob('report-*/report.json'))
  report=max(checks,key=lambda p:p.stat().st_mtime)
  state.setdefault('changes',[]).append({'round':round+1,'result':result,'report':str(report.parent),'checks':json.loads(report.read_text(encoding='utf-8'))['checks']});save()
  collect('02-after-'+str(round+1));w.grab().save(str(RUN/('ui-change-'+str(round+1)+'.png')))
  if result['status']!='complete':
   # Inspect failure, restore baseline, then continue independent app/UI acceptance.
   state['change_limit']='ChangeInfo API chưa đạt; dừng các lượt đổi tiếp';save();break
 for check in (w.random_brand,w.random_model_choice,w.random_country,w.random_sim):check.setChecked(False)
 select_backup(original);action('restore','GUI restore hồ sơ gốc sau ChangeInfo')
 # Fixture setup is intentionally separate from the GUI operation under test.
 fixture=ROOT/'build/acceptance-fixture';result=adb.run(['install-multiple','--no-incremental',str(fixture/'base.apk'),str(fixture/'split.apk')],SERIAL,timeout=180);assert 'Success' in result,result;owned.add(PACKAGE)
 adb.shell(SERIAL,'am start -W -n '+PACKAGE+'/vn.local.hchanger.acceptance.MainActivity')
 meta=w.service().apps.metadata(SERIAL,PACKAGE);assert len(meta['apk_paths'])==2,meta;state['fixture_before']=meta;marker('ORIGINAL');state['markers_before']=read_markers();save()
 invoke('settings');w.packages.setPlainText(PACKAGE)
 appbackup=action('backup_apps','GUI backup app base/split CE/DE')['result'];state['app_backup']=appbackup;save()
 marker('MODIFIED');state['markers_modified']=read_markers();save()
 select_backup(appbackup);action('restore','GUI restore app cùng UID');assert read_markers()=={'ce':'ORIGINAL','de':'DE_ORIGINAL'};state['markers_same_uid']=read_markers();save()
 select_backup(appbackup);action('rollback','GUI Undo Restore dữ liệu MODIFIED');assert read_markers()=={'ce':'MODIFIED','de':'DE_MODIFIED'}
 # Reinstall own package and consume its previous UID with a separate own fixture.
 result=adb.run(['uninstall',PACKAGE],SERIAL);assert 'Success' in result;owned.remove(PACKAGE)
 w.tabs.setCurrentIndex(0)
 with patch('s9tool.gui.QFileDialog.getOpenFileName',return_value=(str(fixture/'holder.apk'),'')):
  click(w.findChild(QPushButton,'device_install-apk_'+SERIAL))
 wait_worker('GUI cài UID holder');owned.add(HOLDER)
 select_backup(appbackup);context('Cài APK từ backup','GUI cài lại base + split từ backup');owned.add(PACKAGE)
 adb.shell(SERIAL,'am start -W -n '+PACKAGE+'/vn.local.hchanger.acceptance.MainActivity')
 current=w.service().apps.metadata(SERIAL,PACKAGE);state['fixture_reinstalled']=current;save()
 assert current['uid']!=meta['uid'],('UID did not change',meta['uid'],current['uid']);assert len(current['apk_paths'])==2
 marker('REINSTALLED');select_backup(appbackup);action('restore','GUI restore app UID/APK path mới')
 assert read_markers()=={'ce':'ORIGINAL','de':'DE_ORIGINAL'};state['markers_new_uid']=read_markers();save()
 select_backup(appbackup);context('Kiểm tra sau khôi phục','GUI kiểm tra app sau restore không ghi lại')
 # Mirror uses visible device icon, then original process is stopped.
 w.tabs.setCurrentIndex(0);click(w.findChild(QPushButton,'device_mirror_'+SERIAL));QTest.qWait(8000);assert w.mirrors.running(SERIAL)
 click(w.findChild(QPushButton,'device_mirror_'+SERIAL));assert not w.mirrors.running(SERIAL)
 state['steps'].append({'label':'GUI mirror mở/tắt','status':'complete'});save()
 invoke('settings');action('discover_partitions','GUI phát hiện TWRP, trở lại Home')
 for name,check in w.partition_choices.items():
  wanted=name=='boot'
  if check.isChecked()!=wanted:click(check)
 assert w.partitions.text()=='boot'
 boot=action('backup_partitions','GUI backup Boot mới của máy')['result'];state['boot_backup']=boot;save()
 select_backup(boot);action('integrity','GUI kiểm tra hash bản Boot')
 state['status']='passed' if all(s['status']=='complete' for s in state['steps']) else 'partial'
except Exception as exc:
 state['status']='failed';state['error']=str(exc);say('STOP '+str(exc))
finally:
 if not (w.worker and w.worker.isRunning()):
  for package in list(owned):
   try:adb.run(['uninstall',package],SERIAL);owned.remove(package)
   except Exception as exc:state.setdefault('cleanup_errors',[]).append(package+': '+str(exc))
  if original:
   try:
    with w.queue.lock:w.queue.jobs.clear()
    select_backup(original);action('restore','GUI restore hồ sơ gốc cuối nghiệm thu');state['restored']=True
    w.tabs.setCurrentIndex(0);action('verify','GUI đo lại sau khôi phục');collect('03-restored');adb.android(SERIAL,reboot=False)
   except Exception as exc:state['restore_error']=str(exc);state['status']='failed'
 state['owned_fixture_remaining']=list(owned);save();(RUN/'gui.log').write_text(w.log.toPlainText(),encoding='utf-8');w.close();print('ACCEPTANCE SESSION '+str(RUN),flush=True)
if state['status']=='failed':raise SystemExit(1)
