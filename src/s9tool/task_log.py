"""Stable task log location, usable even before a queue result is saved."""
from pathlib import Path
from .adb import identifier


def log_path(root,serial,job_id):
    return Path(root)/'Logs'/(identifier(serial)+'-'+identifier(job_id)+'.log')
