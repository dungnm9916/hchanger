from __future__ import annotations
import copy
import re
import tarfile
from pathlib import PurePosixPath
from .storage import validate_tar

LABEL=re.compile(r'u:object_r:[A-Za-z0-9_]+:s0(?::c\d+(?:,c\d+)*)?')


def restore_plan(meta, current, labels, current_labels):
    """Use observed target policy; never derive SELinux categories from a UID formula."""
    uid=int(current['uid'])
    if not 10000 <= uid < 100000:raise ValueError('Chỉ khôi phục app user 0 có UID riêng')
    observed={e['path']:e['label'] for e in current_labels}
    mapped=[]
    for entry in labels:
        path=entry['path'];label=entry['label']
        if not LABEL.fullmatch(label):raise ValueError('SELinux label không hợp lệ')
        root=next((r for r in meta['roots'] if path=='/'+r or path.startswith('/'+r+'/')),None)
        if not root:raise ValueError('Label ngoài package')
        if uid!=meta['uid']:
            target=observed.get('/'+root)
            if not target or not LABEL.fullmatch(target):raise ValueError('Thiếu SELinux label gốc trên máy đích')
            # Category-bearing app labels follow the fresh installed package's root.
            # Non-category labels (e.g. symlinks to APK libraries) stay unchanged.
            if ':s0:' in label:
                if ':s0:' not in target:raise ValueError('Không xác định được MCS của app đích')
                label=label.split(':s0')[0]+':s0'+target.split(':s0',1)[1]
        mapped.append({'path':path,'label':label})
    old={str(PurePosixPath(p).parent) for p in meta['apk_paths']}
    new={str(PurePosixPath(p).parent) for p in current['apk_paths']}
    if len(old)!=1 or len(new)!=1:raise ValueError('APK splits phải cùng một thư mục package')
    return {'uid':uid,'labels':mapped,'old_code':old.pop(),'new_code':new.pop(),
            'apk_paths':current['apk_paths'],'versionCode':current['versionCode']}


def prepare_archive(source, target, roots, plan):
    validate_tar(source,tuple(roots),managed_links=True)
    with tarfile.open(source,'r:*') as archive,tarfile.open(target,'w') as output:
        for original in archive:
            item=copy.copy(original)
            if item.issym() and item.linkname.startswith('/data/app/'):
                if not (item.linkname==plan['old_code'] or item.linkname.startswith(plan['old_code']+'/')):
                    raise ValueError('Symlink APK trỏ sang package khác')
                item.linkname=plan['new_code']+item.linkname[len(plan['old_code']):]
            if item.uid==plan.get('source_uid',item.uid):
                item.uid=plan['uid'];item.gid=plan['uid']
            output.addfile(item,archive.extractfile(original) if original.isfile() else None)
    validate_tar(target,tuple(roots),managed_links=True)
