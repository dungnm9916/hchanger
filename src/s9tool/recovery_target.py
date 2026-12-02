"""UI routing only; backend still verifies physical identity before Restore."""
import json
from pathlib import Path


def matches_target(original,selected,folder,snapshots):
    if len(selected)!=1:return False
    if selected[0]==original:return True
    try:
        path=Path(folder)/'manifest.json'
        if path.is_symlink() or not path.is_file() or path.stat().st_size>8*1024**2:return False
        record=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(record,dict) or record.get('serial')!=original:return False
        physical=record.get('device',{}).get('physical_serial')
        if not isinstance(physical,str) or not physical:return False
        matches=[serial for serial,row in snapshots.items() if row.get('state') in ('device','recovery')
                 and row.get('physical_serial')==physical]
        return matches==selected
    except (OSError,ValueError,TypeError,AttributeError):return False
