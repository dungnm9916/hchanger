import io,json,gzip,hashlib,tarfile,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from s9tool.apps import Apps
from s9tool.app_restore import restore_plan,prepare_archive
from s9tool.adb import DeviceError,InfrastructureError,Adb
from s9tool.storage import Store,write_json,sha256,validate_app_tar
from s9tool.partitions import Partitions
from s9tool.queue import JobQueue,Job
from s9tool.locking import DeviceLease
from s9tool.selection import choose_profile,changeable

class FeatureTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.store=Store(self.root/'Backups')
 def tearDown(self):self.temp.cleanup()
 def app_fixture(self,uid=10123,code='/data/app/old/com.test',content=b'ORIGINAL'):
  folder,record=self.store.begin('phone','apps',{'api':'32','serial':'phone'})
  package='com.test.app';app=folder/package;app.mkdir()
  roots=['data/user/0/'+package,'data/user_de/0/'+package]
  inventory=''
  with tarfile.open(app/'data.tar','w') as archive:
   for root in roots:
    d=tarfile.TarInfo(root);d.type=tarfile.DIRTYPE;d.uid=uid;d.gid=uid;archive.addfile(d)
    f=tarfile.TarInfo(root+'/value');f.size=len(content);f.uid=uid;f.gid=uid;archive.addfile(f,io.BytesIO(content))
    inventory+=hashlib.sha256(content).hexdigest()+'  /'+root+'/value\n'
   link=tarfile.TarInfo(roots[0]+'/lib');link.type=tarfile.SYMTYPE;link.linkname=code+'/lib/arm64';archive.addfile(link)
  (app/'data-files.sha256').write_text(inventory)
  labels=[{'path':'/'+r,'label':f'u:object_r:app_data_file:s0:c{uid-10000},c256'} for r in roots]
  labels += [{'path':'/'+r+'/value','label':labels[0]['label']} for r in roots]
  labels += [{'path':'/'+roots[0]+'/lib','label':'u:object_r:apk_data_file:s0'}]
  write_json(app/'labels.json',labels)
  apks=[]
  for i,data in enumerate((b'BASE',b'SPLIT')):
   p=app/f'apk-{i}.apk';p.write_bytes(data);apks.append({'name':p.name,'sha256':sha256(p)})
  meta={'package':package,'uid':uid,'versionCode':'7','api':'32','apk_paths':[code+'/base.apk',code+'/split.apk'],'apks':apks,'roots':roots}
  record['apps']=[meta];record['profile_backup']='profile'
  profile=folder/'profile';profile.mkdir();(profile/'snapshot.json').write_text('[]')
  pm={'schema':1,'serial':'phone','kind':'profile','status':'incomplete','files':[],'restores':[],'last_restore':None}
  self.store.finish(profile,pm);write_json(folder/'apps.json',record['apps']);self.store.finish(folder,record)
  return folder,meta,labels,inventory
 def test_app_roundtrip_split_uid_and_library_path_remapping(self):
  folder,meta,labels,inventory=self.app_fixture()
  safety,current,target_labels,_=self.app_fixture(uid=10456,code='/data/app/new/com.test',content=b'MODIFIED')
  adb=Mock();adb.inspect.return_value={'api':'32','twrp':''};rom=Mock();apps=Apps(adb,self.store,rom)
  apps.metadata=Mock(return_value=current);apps.backup=Mock(return_value=safety);apps._launch=Mock()
  def pull(serial,remote,local):Path(local).write_bytes(b'BASE' if remote.endswith('base.apk') else b'SPLIT')
  adb.pull.side_effect=pull
  pushed={}
  def push(serial,local,remote):pushed[remote]=Path(local).read_bytes()
  adb.push.side_effect=push
  expected=restore_plan(meta,current,labels,target_labels)
  def shell(serial,cmd,**kwargs):
   if cmd.startswith('sha256sum /tmp/'):return hashlib.sha256(pushed['/tmp/s9tool-app.tar']).hexdigest()+'  /tmp/s9tool-app.tar'
   if cmd.startswith('ls -Zd '):
    path=cmd.split(' ',2)[2];return next(e['label']+' '+path for e in expected['labels'] if e['path']==path)
   if cmd.startswith('find '):return inventory
   return ''
  adb.shell.side_effect=shell
  self.assertEqual(apps.restore('phone',folder),safety)
  state=json.loads(folder.with_name(folder.name+'.restore-state.json').read_text())
  self.assertEqual(state['targets'][meta['package']]['uid'],10456);self.assertEqual(state['stage'],'complete')
  self.assertEqual(self.store.load(folder)['restores'].__len__(),1)
  with tarfile.open(fileobj=io.BytesIO(pushed['/tmp/s9tool-app.tar'])) as archive:
   self.assertEqual(archive.getmember(meta['roots'][0]+'/lib').linkname,'/data/app/new/com.test/lib/arm64')
   self.assertEqual(archive.getmember(meta['roots'][0]+'/value').uid,10456)
   self.assertEqual(archive.extractfile(meta['roots'][0]+'/value').read(),b'ORIGINAL')
  self.assertTrue(any('chown -hR 10456:10456' in c.args[1] for c in adb.shell.call_args_list))
  apps._launch.assert_called_once_with('phone',meta['package'])
 def test_missing_mcs_prevents_uid_remap(self):
  _,meta,labels,_=self.app_fixture();current={**meta,'uid':10456}
  with self.assertRaisesRegex(ValueError,'Thiếu SELinux'):restore_plan(meta,current,labels,[])
 def test_library_link_to_other_package_rejected(self):
  folder,meta,labels,_=self.app_fixture(code='/data/app/other')
  plan={'old_code':'/data/app/expected','new_code':'/data/app/new','uid':10123,'source_uid':10123}
  with self.assertRaisesRegex(ValueError,'package khác'):prepare_archive(folder/meta['package']/'data.tar',self.root/'prepared.tar',meta['roots'],plan)
 def test_split_apk_mismatch_stops_before_safety_or_writes(self):
  folder,meta,_,_=self.app_fixture();adb=Mock();adb.inspect.return_value={'api':'32','twrp':''}
  adb.pull.side_effect=lambda s,r,l:Path(l).write_bytes(b'WRONG')
  apps=Apps(adb,self.store,Mock());apps.metadata=Mock(return_value=meta);apps.backup=Mock()
  with self.assertRaisesRegex(DeviceError,'signature'):apps.restore('phone',folder)
  apps.backup.assert_not_called();adb.recovery.assert_not_called();adb.push.assert_not_called()
 def test_different_version_stops_before_safety(self):
  folder,meta,_,_=self.app_fixture();adb=Mock();adb.inspect.return_value={'api':'32','twrp':''}
  apps=Apps(adb,self.store,Mock());apps.metadata=Mock(return_value={**meta,'versionCode':'8'});apps.backup=Mock()
  with self.assertRaisesRegex(DeviceError,'phiên bản'):apps.restore('phone',folder)
  apps.backup.assert_not_called();adb.push.assert_not_called()
 def test_install_missing_passes_base_and_splits(self):
  folder,meta,_,_=self.app_fixture();adb=Mock();adb.inspect.return_value={'api':'32','twrp':''};adb.shell.return_value='';adb.run.return_value='Success'
  apps=Apps(adb,self.store,Mock());apps.metadata=Mock(return_value=meta)
  adb.shell.side_effect=['',meta['apks'][0]['sha256'],meta['apks'][1]['sha256']]
  apps.install_missing('phone',folder,meta['package'])
  args=adb.run.call_args.args[0];self.assertEqual(args[:2],['install-multiple','--no-incremental']);self.assertEqual(len(args[2:]),2)
 def test_install_backup_never_overwrites_existing_app(self):
  folder,meta,_,_=self.app_fixture();adb=Mock();adb.inspect.return_value={'api':'32','twrp':''};adb.shell.return_value='package:/data/app/base.apk'
  with self.assertRaises(DeviceError):Apps(adb,self.store,Mock()).install_missing('phone',folder,meta['package'])
  adb.run.assert_not_called()
 def test_incomplete_backup_records_error_and_stays_unrestorable(self):
  adb=Mock();adb.inspect.return_value={'api':'32','twrp':''};apps=Apps(adb,self.store,Mock());apps.metadata=Mock(side_effect=DeviceError('CE locked'))
  with self.assertRaises(DeviceError):apps.backup('phone',['com.test.app'])
  record=self.store.list()[0];self.assertEqual(record['status'],'incomplete');self.assertIn('CE locked',record['error'])
  with self.assertRaises(ValueError):self.store.load(record['folder'])
 def test_finish_hash_failure_never_publishes_complete(self):
  folder,record=self.store.begin('phone','profile',{});(folder/'value').write_bytes(b'x')
  with patch('s9tool.storage.sha256',side_effect=['a'*64,'b'*64]):
   with self.assertRaises(ValueError):self.store.finish(folder,record)
  self.assertEqual(json.loads((folder/'manifest.json').read_text())['status'],'incomplete')
 def test_random_500_rounds_keep_model_and_region_groups(self):
  project=Path(__file__).resolve().parents[1]
  models=[json.loads(p.read_text(encoding='utf-8')) for p in (project/'profiles').glob('*.json')]
  models.append({'schema':1,'extended':{'hardware.bound':'true','hardware.model':'Incomplete'}})
  regions=json.loads((project/'data/regions.json').read_text(encoding='utf-8'))['countries']
  seen=set()
  for seed in range(500):
   profile=choose_profile(models[0],models,regions,model=True,country=True,sim=True,seed=seed)
   self.assertTrue(changeable(profile));b=profile['build'];e=profile['extended'];i=profile['identity']
   if e.get('hardware.bound')=='true':self.assertEqual(b['model'],e['hardware.model']);self.assertEqual(b['product'],e['hardware.product'])
   r=next(r for r in regions if r['latitude']==e['gps.latitude'] and r['longitude']==e['gps.longitude'])
   self.assertIn({'name':i['operator.name'],'numeric':i['operator.numeric']},r['carriers']);seen.add(r['code'])
  self.assertEqual(len(seen),8)
 def test_incomplete_model_never_selected(self):
  bad={'schema':1,'extended':{'hardware.bound':'true','hardware.model':'Reference'}}
  with self.assertRaises(ValueError):choose_profile(bad,[bad],[],model=True,seed=1)
 def test_queue_checkpoint_survives_interruption_without_replaying(self):
  path=self.root/'queue/session.json';q=JobQueue(path);q.add(Job('phone','partitions-restore',{}))
  with self.assertRaises(KeyboardInterrupt):q.run(lambda j:(_ for _ in ()).throw(KeyboardInterrupt()),lambda m:None)
  records=JobQueue.interrupted(path.parent);self.assertEqual(records[0]['active']['serial'],'phone')
  fresh=JobQueue();self.assertFalse(fresh.jobs);self.assertEqual(fresh.results,[])
 def test_queue_usb_loss_stops_other_jobs_no_retry(self):
  path=self.root/'queue/session.json';q=JobQueue(path);q.add(Job('a','test',{}));q.add(Job('b','test',{}));seen=[]
  def run(job):seen.append(job.serial);raise InfrastructureError('device offline')
  q.run(run,lambda m:None);self.assertEqual(seen,['a']);self.assertFalse(q.jobs);self.assertFalse(JobQueue.interrupted(path.parent))
 def test_global_device_lock_shared_between_backup_roots(self):
  a=DeviceLease.for_serial('fixture-global');b=DeviceLease.for_serial('fixture-global');self.assertEqual(a.path,b.path)
  a.acquire()
  try:
   with self.assertRaises(RuntimeError):b.acquire()
   c=DeviceLease.for_serial('fixture-other');c.acquire();c.release()
  finally:a.release()
 def test_partition_bad_archive_blocks_before_device(self):
  folder,record=self.store.begin('phone','partitions',{'serial':'phone'});record['partitions']={'system':{'bytes':100,'method':'raw-gzip-in-twrp','block':'/dev/block/by-name/SYSTEM'}}
  (folder/'system.img.gz').write_bytes(gzip.compress(b'short'));write_json(folder/'partitions.json',record['partitions']);self.store.finish(folder,record)
  adb=Mock()
  with self.assertRaisesRegex(ValueError,'kích thước'):Partitions(adb,self.store).restore('phone',folder)
  adb.recovery.assert_not_called();adb.push.assert_not_called()
 def test_partition_verify_never_rewrites_after_boot_timeout(self):
  folder,record=self.store.begin('phone','partitions',{'serial':'phone'});(folder/'value').write_bytes(b'x');self.store.finish(folder,record)
  state=folder.with_name(folder.name+'.restore-state.json');write_json(state,{'stage':'written','serial':'phone','partitions':['boot']})
  adb=Mock();partitions=Partitions(adb,self.store);result=partitions.verify_restore('phone',folder)
  self.assertEqual(result['status'],'home-verified');adb.android.assert_called_once_with('phone',reboot=False);adb.push.assert_not_called();adb.shell.assert_not_called()
  partitions.verify_restore('phone',folder);self.assertEqual(len(self.store.load(folder)['restores']),1)
 def test_partition_verify_blocks_uncertain_write(self):
  folder,record=self.store.begin('phone','partitions',{'serial':'phone'});(folder/'value').write_bytes(b'x');self.store.finish(folder,record)
  write_json(folder.with_name(folder.name+'.restore-state.json'),{'stage':'writing','serial':'phone','partitions':['boot']})
  adb=Mock()
  with self.assertRaises(DeviceError):Partitions(adb,self.store).verify_restore('phone',folder)
  adb.android.assert_not_called()

 def raw_partition_fixture(self):
  folder,record=self.store.begin('phone','partitions',{'serial':'phone'})
  entry={'bytes':1000,'method':'raw-gzip-in-twrp','block':'/dev/block/by-name/SYSTEM'}
  record['partitions']={'system':entry};record['physical_serial']='phone'
  (folder/'system.img.gz').write_bytes(gzip.compress(b'x'*1000));write_json(folder/'partitions.json',record['partitions']);self.store.finish(folder,record)
  return folder,entry
 def test_raw_partition_usb_loss_keeps_checkpoint_and_never_retries(self):
  folder,entry=self.raw_partition_fixture();adb=Mock();adb.prop.return_value='phone'
  part=Partitions(adb,self.store);part.discover=Mock(return_value={'system':entry})
  def shell(serial,cmd,**kwargs):
   if cmd=='df -Pk /sdcard':return 'Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/data 9999999 100 9999899 1% /sdcard'
   if cmd.startswith('sha256sum ') and cmd.endswith('.img.gz'):return sha256(folder/'system.img.gz')
   if cmd.startswith('toybox stat'):return '1000'
   if cmd.startswith('sha256sum '):return hashlib.sha256(b'x'*1000).hexdigest()
   if cmd.startswith('set -e; dd '):raise InfrastructureError('device offline')
   return ''
  adb.shell.side_effect=shell
  with self.assertRaises(InfrastructureError):part.restore('phone',folder)
  state=json.loads(folder.with_name(folder.name+'.restore-state.json').read_text())
  self.assertEqual(state['stage'],'writing');self.assertEqual(state['current'],'system')
  self.assertEqual(sum(c.args[1].startswith('set -e; dd ') for c in adb.shell.call_args_list),1)
  adb.android.assert_not_called()
 def test_partition_staging_space_failure_prevents_push_and_write(self):
  folder,entry=self.raw_partition_fixture();adb=Mock();adb.prop.return_value='phone';adb.shell.return_value='/dev/data 100 99 1 99% /sdcard'
  part=Partitions(adb,self.store);part.discover=Mock(return_value={'system':entry})
  with self.assertRaisesRegex(DeviceError,'dung lượng staging'):part.restore('phone',folder)
  adb.push.assert_not_called();adb.android.assert_not_called()
 def test_recovery_serial_mismatch_prevents_partition_staging(self):
  folder,entry=self.raw_partition_fixture();adb=Mock();adb.prop.return_value='other'
  part=Partitions(adb,self.store);part.discover=Mock(return_value={'system':entry})
  with self.assertRaisesRegex(DeviceError,'Serial'):part.restore('phone',folder)
  adb.push.assert_not_called()
 def test_restore_method_mismatch_prevents_staging(self):
  folder,entry=self.raw_partition_fixture();adb=Mock();adb.prop.return_value='phone'
  part=Partitions(adb,self.store);part.discover=Mock(return_value={'system':{**entry,'method':'twrp'}})
  with self.assertRaisesRegex(DeviceError,'Bố cục'):part.restore('phone',folder)
  adb.push.assert_not_called()
 def test_app_space_failure_prevents_tar_collection(self):
  adb=Mock();adb.shell.side_effect=['yes','','yes','','yes','','1024 /data/data/com.test.app']
  apps=Apps(adb,self.store,Mock())
  with patch('s9tool.apps.shutil.disk_usage',return_value=Mock(free=1)):
   with self.assertRaisesRegex(DeviceError,'dung lượng'):apps._data_backup('phone','com.test.app',self.root/'app')
  adb.stream.assert_not_called()
 def test_queue_journal_error_before_action_blocks_device(self):
  q=JobQueue(self.root/'queue/session.json');q.add(Job('phone','change',{}));execute=Mock()
  with patch('s9tool.queue.write_json',side_effect=OSError('disk full')):
   with self.assertRaises(OSError):q.run(execute,lambda m:None)
  execute.assert_not_called()
 def test_queue_journal_error_after_action_stops_without_replay(self):
  q=JobQueue(self.root/'queue/session.json');q.add(Job('phone','change',{}));q.add(Job('other','change',{}));execute=Mock(return_value='finished')
  original=write_json;calls=0
  def save(path,data):
   nonlocal calls
   calls+=1
   if calls>1:raise OSError('disk full')
   original(path,data)
  with patch('s9tool.queue.write_json',side_effect=save):q.run(execute,lambda m:None)
  execute.assert_called_once();self.assertEqual(q.results[0]['status'],'failed');self.assertFalse(q.jobs)

 def test_queue_move_preserves_pending_once(self):
  old=self.root/'old/session.json';new=self.root/'new/session.json';q=JobQueue(old);q.add(Job('phone','change',{}));q.move_journal(new)
  self.assertEqual(JobQueue.interrupted(old.parent),[]);self.assertEqual(len(JobQueue.interrupted(new.parent)),1)
 def test_boot_image_bad_header_is_not_restorable(self):
  folder=self.root/'badboot';(folder/'twrp').mkdir(parents=True);(folder/'twrp/boot.emmc.win').write_bytes(b'x'*1000)
  record={'partitions':{'boot':{'bytes':1000,'method':'twrp'}}}
  with self.assertRaisesRegex(ValueError,'header'):Partitions.validate_contents(folder,record)
 def test_backup_requires_device_space_before_twrp_command(self):
  adb=Mock();adb.inspect.return_value={'serial':'phone'};adb.prop.return_value='phone'
  adb.shell.side_effect=['boot-id','/dev/data 100 99 1 99% /sdcard']
  part=Partitions(adb,self.store);part.discover=Mock(return_value={'boot':{'bytes':1000,'block':'/dev/block/by-name/BOOT','method':'twrp'}})
  with patch('s9tool.partitions.Rom.mount'),patch('s9tool.partitions.shutil.disk_usage',return_value=Mock(free=10**10)):
   with self.assertRaisesRegex(DeviceError,'dung lượng lưu backup'):part.backup('phone',['boot'])
  self.assertFalse(any(c.args[1].startswith('twrp backup') for c in adb.shell.call_args_list))
  record=self.store.list()[0];self.assertEqual(record['status'],'incomplete');self.assertIn('dung lượng',record['error'])

 def test_adb_named_device_disconnect_classified_as_infrastructure(self):
  adb=Adb(self.root/'adb.exe')
  result=Mock(returncode=1,stdout=b'',stderr=b"adb: device 'phone' not found")
  with patch('s9tool.adb.subprocess.run',return_value=result):
   with self.assertRaises(InfrastructureError):adb.run(['shell','id'],'phone')
 def test_adb_timeout_stops_queue_instead_of_retry(self):
  import subprocess
  adb=Adb(self.root/'adb.exe')
  with patch('s9tool.adb.subprocess.run',side_effect=subprocess.TimeoutExpired('adb',1)):
   with self.assertRaisesRegex(InfrastructureError,'không tự chạy lại'):adb.run(['shell','id'],'phone')

if __name__=='__main__':unittest.main()
