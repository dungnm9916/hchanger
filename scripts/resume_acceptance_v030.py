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
RUN=Path((ROOT/'build/current-acceptance-session.txt').read_text().strip())
COLROOT=RUN/'collector-root'
COLSCRIPT=Path(os.environ['HCHANGER_COLLECTOR_SCRIPT'])
state=json.loads((RUN/'QA-STATE.json').read_text(encoding='utf-8'));state['status']='running'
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
original=state['original_snapshot'];owned=set(state.get('owned_fixture_remaining',[]));appbackup=state['app_backup']
try:
 invoke('refresh_devices');assert w.devices.rowCount()==1 and w.devices.item(0,1).text()==SERIAL
 click(w.findChild(QCheckBox,'select_'+SERIAL));assert w.selected()==[SERIAL]
 info=adb.inspect(SERIAL)
 if info['twrp']:adb.android(SERIAL)
 assert read_markers()=={'ce':'REINSTALLED','de':'DE_REINSTALLED'},'Fixture no longer matches pending test; preserve current data'
 select_backup(appbackup);action('restore','GUI resume nghiệm thu restore UID/APK path mới')
 assert read_markers()=={'ce':'ORIGINAL','de':'DE_ORIGINAL'};state['markers_new_uid']=read_markers();save()
 select_backup(appbackup);context('Kiểm tra sau khôi phục','GUI kiểm tra app sau restore không ghi lại')
 w.tabs.setCurrentIndex(0);click(w.findChild(QPushButton,'device_mirror_'+SERIAL));QTest.qWait(8000);assert w.mirrors.running(SERIAL)
 click(w.findChild(QPushButton,'device_mirror_'+SERIAL));assert not w.mirrors.running(SERIAL)
 state['steps'].append({'label':'GUI mirror mở/tắt','status':'complete'});save()
 invoke('settings');action('discover_partitions','GUI phát hiện TWRP, trở lại Home')
 for name,check in w.partition_choices.items():
  if check.isChecked()!=(name=='boot'):click(check)
 assert w.partitions.text()=='boot'
 boot=action('backup_partitions','GUI backup Boot mới của máy')['result'];state['boot_backup']=boot;save()
 select_backup(boot);action('integrity','GUI kiểm tra hash bản Boot')
 state['status']='partial' # The SIM API failure remains an acceptance limitation.
except Exception as exc:state['status']='failed';state['error']=str(exc);say('STOP '+str(exc))
finally:
 if not(w.worker and w.worker.isRunning()):
  try:
   with w.queue.lock:w.queue.jobs.clear()
   invoke('refresh_devices')
   row=next(i for i in range(w.devices.rowCount()) if w.devices.item(i,1).text()==SERIAL)
   w.devices.item(row,0).setCheckState(Qt.CheckState.Checked)
   select_backup(original);action('restore','GUI restore hồ sơ gốc cuối nghiệm thu');state['restored']=True
   for package in list(owned):
    result=adb.run(['uninstall',package],SERIAL);assert 'Success' in result;owned.remove(package)
   w.tabs.setCurrentIndex(0);action('verify','GUI đo lại sau khôi phục');collect('03-restored');adb.android(SERIAL,reboot=False)
  except Exception as exc:state['restore_error']=str(exc);state['status']='failed'
 state['owned_fixture_remaining']=list(owned);save();(RUN/'gui.log').write_text(w.log.toPlainText(),encoding='utf-8');w.close();print('ACCEPTANCE SESSION '+str(RUN),flush=True)
if state['status']=='failed':raise SystemExit(1)
