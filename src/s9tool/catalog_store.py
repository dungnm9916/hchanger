"""User catalogs survive release upgrades; never ship them as release assets."""
import json
from pathlib import Path
from .app_preferences import preferences_path
from .storage import write_json
from .catalog import import_catalog,load_builtin,merge_catalog
from .regions import validate_region


def path(root,kind):
    if kind not in ('models','regions'):raise ValueError('Loại catalog không hợp lệ')
    return preferences_path(root).parent/'catalogs'/(kind+'.json')


def saved_path(root,kind):
    new=path(root,kind)
    old=Path(root)/('user-catalog.json' if kind=='models' else 'user-regions.json')
    return new if new.exists() else old


def models(root):
    baseline=load_builtin(root);source=saved_path(root,'models')
    return merge_catalog(baseline,import_catalog(source),prefer_extra=True) if source.exists() else baseline


def regions(root,baseline):
    source=saved_path(root,'regions')
    if not source.exists():return baseline
    if source.stat().st_size>32*1024**2:raise ValueError('Country catalog vượt 32 MiB')
    data=json.loads(source.read_text(encoding='utf-8'))
    if data.get('schema')!=1 or not isinstance(data.get('countries'),list) or not data['countries']:raise ValueError('Country catalog trống')
    custom=[validate_region(r) for r in data['countries']]
    indexed={r['code']:r for r in baseline}
    for row in custom:indexed[row['code']]=row
    return list(indexed.values())


def save_models(root,entries):
    from .profile import validate
    rows=[validate(p) for p in entries]
    if not rows:raise ValueError('Catalog model trống')
    dest=path(root,'models');dest.parent.mkdir(parents=True,exist_ok=True)
    write_json(dest,rows)


def save_regions(root,entries):
    rows=[validate_region(p) for p in entries]
    if not rows or len({r['code'] for r in rows})!=len(rows):raise ValueError('Country catalog trống hoặc trùng code')
    dest=path(root,'regions');dest.parent.mkdir(parents=True,exist_ok=True)
    write_json(dest,{'schema':1,'countries':rows})
