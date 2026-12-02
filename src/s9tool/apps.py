from __future__ import annotations
import json
import re
import shutil
import time
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from .adb import DeviceError, package_name, quote
from .storage import sha256, validate_tar, validate_app_tar, write_json


class Apps:
    def __init__(self, adb, store, rom):
        self.adb, self.store, self.rom = adb, store, rom

    def list(self, serial):
        if self.adb.inspect(serial)["twrp"]:
            raise DeviceError("Danh sách app cần Android")
        return sorted(line.removeprefix("package:") for line in
                      self.adb.shell(serial, "pm list packages -3 --user 0").splitlines() if line.startswith("package:"))

    def _launch(self, serial, package):
        package_name(package)
        resolved=self.adb.shell(serial,'cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER '+package,check=False)
        component=next((line.strip() for line in resolved.splitlines() if line.strip().startswith(package+'/')),None)
        if component:self.adb.shell(serial,'am start -W -n '+quote(component),timeout=45)
        else:self.adb.shell(serial,'monkey -p '+package+' -c android.intent.category.LAUNCHER 1')
        deadline=time.monotonic()+15;stable=0
        while time.monotonic()<deadline:
            stable=stable+1 if self.adb.shell(serial,'pidof '+package,check=False) else 0
            if stable>=2:return
            time.sleep(1)
        raise DeviceError('Không xác nhận app mở ổn định: '+package)

    def verify_restore(self, serial, folder):
        folder=Path(folder);record=self.store.load(folder,serial,'apps')
        checkpoint=folder.with_name(folder.name+'.restore-state.json')
        state=json.loads(checkpoint.read_text(encoding='utf-8'))
        if state.get('serial')!=serial or state.get('stage') not in ('written','complete'):
            raise DeviceError('Checkpoint chưa ghi dữ liệu xong; không thể chỉ xác minh')
        info=self.adb.inspect(serial)
        if info['twrp'] or info['api']!=record['device']['api']:raise DeviceError('Cần Android đúng API sau restore')
        for meta in record['apps']:
            current=self.metadata(serial,meta['package'])
            target=state.get('targets',{}).get(meta['package'],meta)
            if current['uid']!=target['uid'] or current['versionCode']!=meta['versionCode'] or current['apk_paths']!=target['apk_paths']:
                raise DeviceError('Package/UID/version/path khác snapshot')
            hashes=[self.adb.shell(serial,'sha256sum '+quote(remote)).split()[0] for remote in current['apk_paths']]
            if sorted(hashes)!=sorted(apk['sha256'] for apk in meta['apks']):raise DeviceError('APK bytes khác snapshot')
            self._launch(serial,meta['package'])
        if state['stage']!='complete':self.store.restored(folder)
        state['stage']='complete';write_json(checkpoint,state)
        return {'status':'verified','backup':str(folder)}

    def _write_private_data(self, serial, folder, meta, plan=None):
        package = package_name(meta['package'])
        prefixes = ('data/data/'+package, 'data/user/0/'+package, 'data/user_de/0/'+package)
        if set(meta['roots']) - set(prefixes): raise ValueError('Root ngoài package')
        validate_tar(Path(folder)/package/'data.tar', prefixes, managed_links=True)
        validate_app_tar(Path(folder)/package/'data.tar', meta['roots'], (Path(folder)/package/'data-files.sha256').read_text(encoding='utf-8'))
        labels = plan['labels'] if plan else json.loads((Path(folder)/package/'labels.json').read_text(encoding='utf-8'))
        for entry in labels:
            if not re.fullmatch(r'u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?', entry['label']):
                raise ValueError('Label không hợp lệ')
            if any(c in entry['path'] for c in '\r\n\0') or '..' in entry['path'].split('/') or not any(
                    entry['path'] == '/'+p or entry['path'].startswith('/'+p+'/') for p in prefixes):
                raise ValueError('Label target ngoài package')
        with tempfile.TemporaryDirectory() as td:
            source=Path(folder)/package/'data.tar'
            if plan:
                from .app_restore import prepare_archive
                prepared=Path(td)/'data.tar';prepare_archive(source,prepared,meta['roots'],plan);source=prepared
            self.adb.push(serial,source,'/tmp/s9tool-app.tar')
            if self.adb.shell(serial,'sha256sum /tmp/s9tool-app.tar').split()[0] != sha256(source):
                raise DeviceError('Archive truyền lên bị lỗi')
        for prefix in prefixes: self.adb.shell(serial, 'rm -rf '+quote('/'+prefix))
        self.adb.shell(serial,'tar -xpf /tmp/s9tool-app.tar -C /',timeout=3600)
        uid = int(plan['uid'] if plan else meta.get('restore_uid',meta['uid']))
        for prefix in meta['roots']: self.adb.shell(serial,f'chown -hR {uid}:{uid} '+quote('/'+prefix))
        for entry in labels:
            self.adb.shell(serial,'chcon -h '+quote(entry['label'])+' '+quote(entry['path']),check=False)
            if entry['label'] not in self.adb.shell(serial,'ls -Zd '+quote(entry['path'])).split():
                raise DeviceError('SELinux readback không khớp')
        # Verify private contents before boot; extraction success alone is insufficient.
        listing=self.adb.shell(serial,'find '+' '.join(quote('/'+p) for p in meta['roots'])+" -type f -exec sha256sum '{}' ';'",timeout=3600)
        validate_app_tar(Path(folder)/package/'data.tar',meta['roots'],listing)

    def metadata(self, serial, package):
        package_name(package)
        if package not in self.list(serial):
            raise DeviceError("Chỉ hỗ trợ app người dùng đã cài: " + package)
        if self.adb.shell(serial, "am get-current-user") != "0":
            raise DeviceError("Bản đầu chỉ hỗ trợ Android user 0")
        users = self.adb.shell(serial, "am get-started-user-state 0", check=False)
        if "RUNNING_UNLOCKED" not in users:
            raise DeviceError("Mở khóa màn hình/user 0 trước backup app")
        dump = self.adb.shell(serial, "dumpsys package " + package)
        version = re.search(r"versionCode=(\d+)", dump)
        uid = re.search(r"userId=(\d+)", dump)
        signatures = re.search(r"signatures=\[([^\]]+)\]", dump)
        paths = [line.removeprefix("package:") for line in
                 self.adb.shell(serial, "pm path " + package).splitlines() if line.startswith("package:")]
        if not version or not uid or not paths:
            raise DeviceError("Không đọc được package metadata")
        # Exact APK checksums are enforced on restore, stronger than the abbreviated
        # signature representation returned by dumpsys on some Samsung versions.
        return {"package": package, "versionCode": version[1], "uid": int(uid[1]),
                "signatures": signatures[1] if signatures else None, "apk_paths": paths,
                "api": self.adb.prop(serial, "ro.build.version.sdk"), "dump": dump}

    def _data_backup(self, serial, package, directory):
        self.adb.require_data(serial)
        prefixes = ["data/data/" + package, "data/user/0/" + package, "data/user_de/0/" + package]
        roots = []
        for prefix in prefixes:
            if self.adb.shell(serial, "test -d /" + quote(prefix) + " && echo yes", check=False) == "yes":
                self.adb.shell(serial, "test -r /" + quote(prefix))
                roots.append(prefix)
        if not any(p in roots for p in prefixes[:2]):
            raise DeviceError("CE app không có/không giải mã; backup không hoàn tất")
        directory.mkdir(parents=True, exist_ok=True)
        estimates=self.adb.shell(serial,'du -sk '+' '.join(quote('/'+p) for p in roots),timeout=120)
        try:need=sum(int(line.split()[0])*1024 for line in estimates.splitlines())
        except (ValueError,IndexError):raise DeviceError('Không đọc được dung lượng dữ liệu app')
        if not need or shutil.disk_usage(directory).free < need+128*1024**2:
            raise DeviceError('PC không đủ dung lượng dữ liệu app + 128 MB dự phòng')
        target = directory / "data.tar"
        self.adb.stream(serial, "cd / && tar -cf - " + " ".join(quote(p) for p in roots), target)
        validate_tar(target, tuple(prefixes), managed_links=True)
        # Compare a second independent inventory of private file contents.
        listing = self.adb.shell(serial, "find " + " ".join(quote('/'+p) for p in roots) + " -type f -exec sha256sum '{}' ';'", timeout=3600)
        (directory / "data-files.sha256").write_bytes(listing.encode("utf-8"))
        validate_app_tar(target, roots, listing)
        labels_text = self.adb.shell(serial, "find " + " ".join(quote('/'+p) for p in roots) +
                                     " -exec ls -Zd '{}' ';'", timeout=3600)
        labels = []
        for line in labels_text.splitlines():
            line = line.split(' -> ', 1)[0]
            match = re.search(r"(u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?)\s+(/data/[^\r\n]+)$", line.strip())
            if not match or not any(match[2] == '/'+p or match[2].startswith('/'+p+'/') for p in roots):
                raise DeviceError("Không lưu được SELinux label/path; backup chưa hoàn tất")
            labels.append({"label": match[1], "path": match[2]})
        if not labels:
            raise DeviceError("Thiếu SELinux labels")
        write_json(directory / "labels.json", labels)
        return roots

    def backup(self, serial, packages, boot=True):
        if not packages:
            raise ValueError("Chọn ít nhất một app")
        packages = sorted(set(package_name(p) for p in packages))
        device = self.adb.inspect(serial)
        if device["twrp"] or device["api"] != "32":
            raise DeviceError("Bắt đầu backup app từ Android API 32")
        from .runtime_patch import integrated_snapshot_installed
        shared_snapshot = integrated_snapshot_installed(self.adb, serial)
        folder, record = self.store.begin(serial, "apps", device)
        try:
            record["apps"] = []
            for package in packages:
                self.adb.log("Thu APK/metadata: " + package)
                meta = self.metadata(serial, package)
                self.adb.shell(serial, "am force-stop --user 0 " + package)
                app_dir = folder / package
                app_dir.mkdir()
                meta["apks"] = []
                for i, remote in enumerate(meta["apk_paths"]):
                    name = f"apk-{i}.apk"
                    self.adb.pull(serial, remote, app_dir / name)
                    digest=sha256(app_dir/name)
                    if self.adb.shell(serial,'sha256sum '+quote(remote)).split()[0]!=digest:
                        raise DeviceError('APK truyền về PC sai hash: '+package)
                    meta["apks"].append({"name": name, "sha256": digest})
                record["apps"].append(meta)
                meta['status']='apk-collected'
                write_json(folder/'manifest.json',record)
            self.adb.recovery(serial)
            self.adb.require_data(serial)
            for meta in record["apps"]:
                self.adb.log("Thu CE/DE: " + meta["package"])
                meta["roots"] = self._data_backup(serial, meta["package"], folder / meta["package"])
                meta['status']='data-verified'
                write_json(folder/'manifest.json',record)
            # Preserve active identity separately from app tar, for Backup & Change.
            profile_snapshot = self.rom.backup(serial, shared_snapshot=shared_snapshot)
            self.store.mark_internal(profile_snapshot,'app-profile-component')
            shutil.copytree(profile_snapshot, folder/'profile')
            record["profile_backup"] = 'profile'
            write_json(folder / "apps.json", record["apps"])
            self.store.finish(folder, record)
            if boot:
                self.adb.android(serial)
            return folder
        except Exception as exc:
            record["error"]=str(exc)
            write_json(folder/"manifest.json",record)
            raise

    def restore(self, serial, folder):
        folder = Path(folder)
        record = self.store.load(folder, serial, "apps")
        if json.loads((folder/'apps.json').read_text(encoding='utf-8')) != record['apps']:
            raise ValueError('App metadata không khớp manifest')
        if record.get('profile_backup') != 'profile':
            raise ValueError('Backup chưa có snapshot profile độc lập được đóng gói')
        self.store.load(folder/'profile', serial, 'profile')
        device = self.adb.inspect(serial)
        if device["twrp"] or device["api"] != record["device"]["api"]:
            raise DeviceError("Restore app phải bắt đầu từ Android cùng API với backup")
        current_apps={}
        for meta in record["apps"]:
            package = package_name(meta["package"])
            if any(not re.fullmatch(r'apk-\d+\.apk', a['name']) for a in meta['apks']):
                raise ValueError('Tên APK không hợp lệ')
            prefixes = ("data/data/" + package, "data/user/0/" + package, "data/user_de/0/" + package)
            validate_tar(folder / package / "data.tar", prefixes, managed_links=True)
            validate_app_tar(folder/package/'data.tar', meta['roots'], (folder/package/'data-files.sha256').read_text(encoding='utf-8'))
            if set(meta["roots"]) - set(prefixes):
                raise ValueError("Root dữ liệu app không hợp lệ")
            current = self.metadata(serial, package)
            if current["versionCode"] != meta["versionCode"] or current["api"] != meta["api"]:
                raise DeviceError("App khác phiên bản/API: " + package)
            # Pull installed base + splits to verify exact version/signing content.
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                hashes = []
                for i, remote in enumerate(current["apk_paths"]):
                    p = Path(td) / f"{i}.apk"
                    self.adb.pull(serial, remote, p)
                    hashes.append(sha256(p))
            if sorted(hashes) != sorted(a["sha256"] for a in meta["apks"]):
                raise DeviceError("APK/split/signature content khác backup: " + package)
            meta["restore_uid"] = current["uid"]
            current_apps[package]=current
            labels = json.loads((folder / package / "labels.json").read_text(encoding="utf-8"))
            for entry in labels:
                if not re.fullmatch(r"u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?", entry["label"]):
                    raise ValueError("SELinux label không hợp lệ")
                if any(c in entry["path"] for c in '\r\n\0') or '..' in Path(entry["path"]).parts or not any(
                        entry["path"] == '/'+p or entry["path"].startswith('/'+p+'/') for p in prefixes):
                    raise ValueError("SELinux target ngoài app")
        # Keep safety backup before replacing anything; failure stops restore.
        safety = self.backup(serial, [m["package"] for m in record["apps"]], boot=False)
        self.store.mark_internal(safety,'app-restore-safety')
        safety_profile = self.store.load(safety/'profile',serial,'profile')
        from .app_restore import restore_plan,prepare_archive
        plans={}
        # Validate all target labels/library mappings before replacing any package.
        for meta in record['apps']:
            package=meta['package']
            plans[package]=restore_plan(meta,current_apps[package],
                json.loads((folder/package/'labels.json').read_text(encoding='utf-8')),
                json.loads((safety/package/'labels.json').read_text(encoding='utf-8')))
            plans[package]['source_uid']=meta['uid']
            with tempfile.TemporaryDirectory() as td:
                prepared=Path(td)/'check.tar';prepare_archive(folder/package/'data.tar',prepared,meta['roots'],plans[package])
                validate_app_tar(prepared,meta['roots'],(folder/package/'data-files.sha256').read_text(encoding='utf-8'))
        state = folder.with_name(folder.name + ".restore-state.json")
        targets={p:{'uid':v['uid'],'apk_paths':v['apk_paths']} for p,v in plans.items()}
        checkpoint={'serial':serial,'safety_backup':str(safety),'targets':targets}
        write_json(state, {**checkpoint,'stage':'staged'})
        self.adb.require_data(serial)
        self.rom.mount(serial,shared_snapshot=safety_profile.get('shared_snapshot') is True)
        for meta in record["apps"]:
            package = meta["package"]
            self.adb.log('Khôi phục dữ liệu app: '+package)
            self._write_private_data(serial,folder,meta,plans[package])
            write_json(state, {**checkpoint,'stage':'data-written','package':package})
        self.rom.restore(serial, folder/'profile', boot=False, track=False)
        write_json(state, {**checkpoint,'stage':'written'})
        self.adb.android(serial)
        # SELinux labels need package database and Android policy, recovery's
        # restorecon cannot reconstruct app-specific MCS categories reliably.
        root = self.adb.shell(serial, "su -c id", check=False)
        if "uid=0" in root:
            for meta in record["apps"]:
                for prefix in meta["roots"]:
                    self.adb.shell(serial, "su -c " + quote("restorecon -RF /" + prefix))
        # Without root, exact original labels are restored in TWRP; same UID is
        # required above, so we do not invent Android MCS categories.
        for meta in record["apps"]:
            package = meta["package"]
            self._launch(serial,package)
        self.store.restored(folder)
        write_json(state, {**checkpoint,'stage':'complete'})
        return safety

    def rollback(self, serial, failed_folder):
        """Explicit recovery of the pre-restore safety snapshot after USB/boot failure."""
        failed_folder=Path(failed_folder)
        state_file=failed_folder.with_name(failed_folder.name+'.restore-state.json')
        state=json.loads(state_file.read_text(encoding='utf-8'))
        if state.get('serial') != serial or not state.get('safety_backup'):
            raise ValueError('Checkpoint không có safety backup đúng máy')
        safety=Path(state['safety_backup']);record=self.store.load(safety,serial,'apps')
        if record.get('profile_backup') != 'profile' or json.loads((safety/'apps.json').read_text(encoding='utf-8')) != record['apps']:
            raise ValueError('Safety backup metadata không hợp lệ')
        safety_profile = self.store.load(safety/'profile',serial,'profile')
        self.adb.recovery(serial);self.adb.require_data(serial)
        self.rom.mount(serial,shared_snapshot=safety_profile.get('shared_snapshot') is True)
        packages_xml=self.adb.shell(serial,'cat /data/system/packages.xml')
        if '<!DOCTYPE' in packages_xml: raise ValueError('Package XML không hợp lệ')
        tree=ET.fromstring(packages_xml)
        # Validate every package before replacing any data, without Android root.
        for meta in record['apps']:
            package=package_name(meta['package'])
            node=next((n for n in tree.findall('package') if n.get('name')==package),None)
            if node is None or int(node.get('userId','-1')) != meta['uid']:
                raise DeviceError('UID/package không khớp safety backup: '+package)
            for remote,apk in zip(meta['apk_paths'],meta['apks'],strict=True):
                if str(Path(remote).parent).replace('\\','/') != node.get('codePath'):
                    raise DeviceError('APK path khác safety snapshot')
                if self.adb.shell(serial,'sha256sum '+quote(remote)).split()[0] != apk['sha256']:
                    raise DeviceError('APK bytes/signature khác safety snapshot')
            prefixes=('data/data/'+package,'data/user/0/'+package,'data/user_de/0/'+package)
            validate_tar(safety/package/'data.tar',prefixes,managed_links=True)
            validate_app_tar(safety/package/'data.tar',meta['roots'],(safety/package/'data-files.sha256').read_text(encoding='utf-8'))
        for meta in record['apps']:self._write_private_data(serial,safety,meta)
        self.rom.restore(serial,safety/'profile',boot=False,track=False)
        self.adb.android(serial)
        for meta in record['apps']:
            self._launch(serial,meta['package'])
        self.store.restored(safety)
        write_json(state_file,{'serial':serial,'stage':'rolled-back','safety_backup':str(safety)})
        return safety

    def install_missing(self, serial, folder, package):
        """Explicit separate action; never silently downgrade an existing app."""
        record = self.store.load(folder, serial, "apps")
        device=self.adb.inspect(serial)
        if device['twrp'] or device['api']!=record['device']['api']:
            raise DeviceError('Cài APK từ backup cần Android cùng API')
        package_name(package)
        meta = next(m for m in record["apps"] if m["package"] == package)
        if any(not re.fullmatch(r'apk-\d+\.apk', a['name']) for a in meta['apks']):
            raise ValueError('Tên APK không hợp lệ')
        if self.adb.shell(serial, "pm path " + package, check=False):
            raise DeviceError("App đã có; không tự downgrade/ghi đè")
        apks = [str(Path(folder) / package / a["name"]) for a in meta["apks"]]
        result = self.adb.run(["install-multiple", "--no-incremental", *apks], serial, timeout=300)
        if "Success" not in result:
            raise DeviceError(result)
        current=self.metadata(serial,package)
        if current['versionCode']!=meta['versionCode'] or current['api']!=meta['api']:
            raise DeviceError('APK cài xong nhưng metadata không khớp backup')
        hashes=[self.adb.shell(serial,'sha256sum '+quote(remote)).split()[0] for remote in current['apk_paths']]
        if sorted(hashes)!=sorted(a['sha256'] for a in meta['apks']):raise DeviceError('APK/split cài xong không khớp backup')
        return {'package':package,'uid':current['uid'],'splits':len(current['apk_paths']),'status':'installed-verified'}
