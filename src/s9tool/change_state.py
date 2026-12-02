"""Shared GUI/backend recovery policy; API measurements never certify writes."""
import json
from pathlib import Path

FINISHED = {'applied','applied-with-warnings','boot-home-verified','boot-setup-ready',
            'verified','verified-with-gaps','rolled-back','restored'}


def restore_snapshot(state, checkpoint):
    """Return an offerable snapshot only when the writer recorded an incomplete write."""
    stage = state.get('stage')
    count = state.get('verified_writes')
    if stage != 'restore-required' and not (
            stage == 'writing' and type(count) is int and count > 0):
        return None
    checkpoint = Path(checkpoint)
    snapshot = checkpoint.with_name(checkpoint.name.removesuffix('.change-state.json'))
    if (state.get('serial') == checkpoint.parent.name and state.get('backup') and
            Path(state['backup']).resolve() == snapshot.resolve() and
            (snapshot/'manifest.json').is_file()):
        return str(snapshot)
    return None


def needs_restore(state, checkpoint):
    if state.get('stage') in FINISHED:return False
    if (state.get('operation')!='runtime-install' and state.get('stage') in ('profile-applied','post-boot-running')
            and state.get('profile_written') is True and
            (state.get('boot_home_confirmed') is True or state.get('android_ready') is True)):return False
    # Older releases marked a successfully written/booted profile failed if a
    # later Android preference (e.g. locale) failed. Keep history unchanged,
    # but admit the next Change only when its bound transaction proves this.
    if state.get('stage')!='post-boot-failed' or state.get('operation')=='runtime-install':return True
    try:
        checkpoint=Path(checkpoint).resolve()
        transaction=Path(state['transaction']).resolve()
        if transaction.parent!=checkpoint.parent/'Transactions' or transaction.suffix!='.json' or transaction.stat().st_size>2*1024**2:return True
        detail=json.loads(transaction.read_text(encoding='utf-8'))
        verification=detail.get('verification',{})
        proven=(detail.get('stage')=='post-boot-failed' and detail.get('failed_stage')=='post-boot-running'
            and detail.get('serial')==state.get('serial') and bool(state.get('serial'))
            and Path(detail['snapshot']).resolve()==Path(state['backup']).resolve()
            and verification.get('status') in ('verified','verified-with-gaps')
            and verification.get('different')==[] and verification.get('component_failures')==[])
        return not proven
    except (OSError,ValueError,KeyError,TypeError):return True
