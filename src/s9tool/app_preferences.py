"""Keep portable user paths across releases without moving backup data."""
import json
import re
from pathlib import Path
from .storage import write_json


def preferences_path(root):
    root=Path(root)
    return root.parent/'HChanger-Data/preferences.json' if root.name.startswith('HChanger-S9-v') else root/'data/user-preferences.json'


def load_preferences(root):
    try:
        path=preferences_path(root)
        if path.stat().st_size>65536:raise ValueError('Preferences quá lớn')
        data=json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data,dict) and data.get('schema')==1:return data
    except (OSError,ValueError,TypeError):pass
    return {'schema':1}


def quiet_change_enabled(root):
    value=load_preferences(root).get('quiet_change')
    return value if type(value) is bool else True


def save_quiet_change(root,enabled):
    if type(enabled) is not bool:raise ValueError('quiet_change phải là boolean')
    _save_preferences(root,{'quiet_change':enabled})


def _save_preferences(root,updates):
    path=preferences_path(root);path.parent.mkdir(parents=True,exist_ok=True)
    write_json(path,{**load_preferences(root),**updates,'schema':1})


def default_backup_root(root):
    root=Path(root);prefs=preferences_path(root)
    try:
        if prefs.stat().st_size>65536:raise ValueError('Preferences quá lớn')
        data=json.loads(prefs.read_text(encoding='utf-8'))
        if not isinstance(data,dict) or data.get('schema')!=1:raise ValueError('Preferences không hợp lệ')
        value=data.get('backup_root')
        if isinstance(value,str) and Path(value).is_absolute() and Path(value).is_dir():return Path(value)
    except (OSError,ValueError,TypeError):pass
    own=root/'Backups'
    if own.is_dir() and (any(own.glob('*/*.change-state.json')) or any(own.glob('*/*/manifest.json'))):return own
    if root.name.startswith('HChanger-S9-v'):
        candidates=[]
        for sibling in root.parent.glob('HChanger-S9-v*'):
            if sibling==root:continue
            match=re.fullmatch(r'HChanger-S9-v(\d+)\.(\d+)\.(\d+)-dev(\d+)',sibling.name)
            backup=sibling/'Backups'
            if match and backup.is_dir() and (any(backup.glob('*/*.change-state.json')) or any(backup.glob('*/*/manifest.json'))):
                candidates.append((tuple(map(int,match.groups())),backup))
        if candidates:return max(candidates)[1]
    return root/'Backups'


def save_backup_root(root,folder):
    value=Path(folder).resolve()
    _save_preferences(root,{'backup_root':str(value)})


def save_apk_folder(root,folder):
    value=Path(folder)
    if not value.is_absolute() or not value.is_dir():raise ValueError('Thư mục APK / XAPK không tồn tại')
    _save_preferences(root,{'apk_folder':str(value.resolve())})


def package_selection(root):
    try:return _packages(load_preferences(root).get('backup_packages',[]))
    except ValueError:return []


def _packages(values):
    from .adb import package_name
    if not isinstance(values,list) or len(values)>500 or any(not isinstance(v,str) for v in values):raise ValueError('Danh sách tối đa 500 package hợp lệ')
    return list(dict.fromkeys(package_name(value) for value in values))


def save_package_selection(root,values):
    _save_preferences(root,{'backup_packages':_packages(values)})


def uninstall_selection(root):
    try:
        values=_packages(load_preferences(root).get('uninstall_packages',[]))
        from .cleanup import validate_cleanup
        validate_cleanup({'mode':'gmail-apps','uninstall':values})
        return values
    except ValueError:return []


def save_package_policy(root,packages,uninstall):
    from .cleanup import validate_cleanup
    packages=_packages(packages);uninstall=_packages(uninstall)
    validate_cleanup({'mode':'gmail-apps','packages':packages,'uninstall':uninstall})
    _save_preferences(root,{'backup_packages':packages,'uninstall_packages':uninstall})


def backup_mode(root):
    value=load_preferences(root).get('backup_mode')
    return value if value in ('Full Data','Gmail','App') else 'Full Data'


def save_backup_mode(root,value):
    if value not in ('Full Data','Gmail','App'):raise ValueError('Loại backup không hợp lệ')
    _save_preferences(root,{'backup_mode':value})
