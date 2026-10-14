import io
import json
import tempfile
import threading
import tarfile
import unittest
from pathlib import Path
from unittest.mock import patch
from s9tool.profile import validate, properties, randomize
from s9tool.storage import Store, safe_path, validate_tar, validate_app_tar, validate_twrp_tar, write_json
from s9tool.queue import JobQueue, Job
from s9tool.adb import package_name, identifier


class SafetyTests(unittest.TestCase):
    def test_properties_escape(self):
        self.assertEqual(properties({'x': 'a=b:é\\c'}), b'x=a\\=b\\:\\u00e9\\\\c\n')

    def test_invalid_package(self):
        for value in ['com.x;reboot', '../com.x', 'com.x\n', 'com.x$(id)']:
            with self.assertRaises(ValueError):package_name(value)

    def test_invalid_serial(self):
        with self.assertRaises(ValueError):identifier('../phone')

    def test_paths(self):
        for value in ['../a','/a','C:\\a','a/../../b','a\\..\\b']:
            with self.assertRaises(ValueError):safe_path(Path.cwd(),value)

    def test_nan(self):
        with self.assertRaises(ValueError):validate({'schema':1,'extended':{'gps.latitude':'NaN'}})

    def test_unknown_field(self):
        with self.assertRaises(ValueError):validate({'schema':1,'extended':{'imei':'123'}})

    def test_missing_hardware_reference(self):
        with self.assertRaises(ValueError):validate({'schema':1,'extended':{'memory.enabled':'true','memory.totalBytes':'4294967296'}})

    def test_cpu_mismatch(self):
        with self.assertRaises(ValueError):validate({'schema':1,'extended':{'cpu.enabled':'true','cpu.coreCount':'2','cpu.identities':'41:d09:1:0','cpu.maxFrequenciesKHz':'1000000','cpu.referenceStatus':'test'}})

    def test_build_group(self):
        with self.assertRaises(ValueError):validate({'schema':1,'build':{'model':'x'}})

    def test_date_range(self):
        with self.assertRaises(ValueError):validate({'schema':1,'extended':{'install.minDays':'5','install.maxDays':'2'}})

    def test_random_preserves_model(self):
        p={'schema':1,'build':{'brand':'samsung','manufacturer':'samsung','model':'S9','product':'starltexx','device':'starlte'}}
        q=randomize(p,42);self.assertEqual(q['build'],p['build']);self.assertEqual(q['seed'],42)

    def test_corrupt_backup(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td);folder,record=store.begin('phone','profile',{})
            (folder/'data').write_text('a');store.finish(folder,record)
            (folder/'data').write_text('b')
            with self.assertRaises(ValueError):store.load(folder)

    def test_incomplete_backup(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td);folder,_=store.begin('phone','apps',{})
            with self.assertRaises(ValueError):store.load(folder)

    def test_wrong_device_and_kind(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td);folder,record=store.begin('phone','apps',{})
            (folder/'data').write_text('a');store.finish(folder,record)
            with self.assertRaises(ValueError):store.load(folder,'other')
            with self.assertRaises(ValueError):store.load(folder,'phone','profile')

    def test_manifest_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td);folder,m=store.begin('phone','apps',{})
            m.update(status='complete',files=[{'path':'../data','bytes':0,'sha256':'bad'}]);write_json(folder/'manifest.json',m)
            with self.assertRaises(ValueError):store.load(folder)

    def test_tar_traversal_and_symlink(self):
        for name,link in [('../evil',None),('data/user/0/com.test/a','/etc/passwd')]:
            with tempfile.TemporaryDirectory() as td:
                p=Path(td)/'archive.tar'
                with tarfile.open(p,'w') as t:
                    member=tarfile.TarInfo(name)
                    if link:member.type=tarfile.SYMTYPE;member.linkname=link
                    t.addfile(member)
                with self.assertRaises(ValueError):validate_tar(p)

    def test_tar_package_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'archive.tar'
            with tarfile.open(p,'w') as t:t.addfile(tarfile.TarInfo('data/user/0/com.other/file'))
            with self.assertRaises(ValueError):validate_tar(p,('data/user/0/com.test',))

    def test_tar_crlf_corruption(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.tar';p.write_bytes(b'x'*513)
            with self.assertRaises(ValueError):validate_tar(p)

    def test_app_tar_requires_all_roots_and_hashes(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.tar'
            with tarfile.open(p,'w') as t:
                t.addfile(tarfile.TarInfo('data/data/com.test'))
            with self.assertRaises(ValueError):validate_app_tar(p,['data/data/com.test','data/user_de/0/com.test'],'')

    def test_inventory_crlf_blank_lines_preserve_hash_checks(self):
        import hashlib,io
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'app.tar';root='data/data/com.test';content=b'known data'
            with tarfile.open(p,'w') as archive:
                d=tarfile.TarInfo(root);d.type=tarfile.DIRTYPE;archive.addfile(d)
                f=tarfile.TarInfo(root+'/file');f.size=len(content);archive.addfile(f,io.BytesIO(content))
            line=hashlib.sha256(content).hexdigest()+'  /'+root+'/file'
            validate_app_tar(p,[root],line+'\r\r\n')
            with self.assertRaises(ValueError):validate_app_tar(p,[root],'0'*64+line[64:]+'\r\r\n')
            with self.assertRaises(ValueError):validate_app_tar(p,[root],line+'\n'+line)

    def test_twrp_partition_relative_absolute_names(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'data.win'
            with tarfile.open(p,'w') as t:t.addfile(tarfile.TarInfo('/misc_ce/file'))
            self.assertEqual(validate_twrp_tar(p,'data'),1)
            with self.assertRaises(ValueError):validate_tar(p)

    def test_twrp_data_excludes_shared_media(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'data.win'
            with tarfile.open(p,'w') as t:t.addfile(tarfile.TarInfo('/media/0/photo'))
            with self.assertRaises(ValueError):validate_twrp_tar(p,'data')

    def test_symlink_descendant_write_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'data.win'
            with tarfile.open(p,'w') as t:
                m=tarfile.TarInfo('/data/com.test/lib');m.type=tarfile.SYMTYPE;m.linkname='/system/lib';t.addfile(m)
                t.addfile(tarfile.TarInfo('/data/com.test/lib/file'))
            with self.assertRaises(ValueError):validate_twrp_tar(p,'data')

    def test_queue_failure_does_not_touch_other_serial(self):
        q=JobQueue();q.add(Job('a','test',{}));q.add(Job('b','test',{}));seen=[]
        def execute(j):
            seen.append(j.serial)
            if j.serial=='a':raise RuntimeError('offline')
            return 'ok'
        q.run(execute,lambda _:None)
        self.assertEqual(seen,['a','b']);self.assertEqual([r['status'] for r in q.results],['failed','complete'])

    def test_cancel_waits_for_transaction(self):
        q=JobQueue();q.add(Job('a','test',{}));q.add(Job('b','test',{}));seen=[]
        def execute(j):seen.append(j.serial);q.cancel.set();return 'finished'
        q.run(execute,lambda _:None);self.assertEqual(seen,['a']);self.assertFalse(q.jobs)

    def test_restore_history(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td);folder,m=store.begin('a','profile',{})
            (folder/'data').write_text('x');store.finish(folder,m);store.restored(folder)
            self.assertEqual(len(store.load(folder)['restores']),1)


if __name__=='__main__':unittest.main()
