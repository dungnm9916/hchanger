from __future__ import annotations
import threading
import uuid
import json
from pathlib import Path
from datetime import datetime, timezone
from collections import deque
from dataclasses import dataclass, field, asdict
from .adb import InfrastructureError
from .storage import write_json


@dataclass
class Job:
    serial: str
    action: str
    payload: dict
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


class JobQueue:
    """Single writer queue; cancellation is honored only between transactions."""
    def __init__(self, journal=None):
        self.jobs = deque()
        self.cancel = threading.Event()
        self.lock = threading.RLock()
        self.results = []
        self.journal = Path(journal) if journal else None
        self.active = None

    def _save(self):
        with self.lock:
            if self.journal:
                self.journal.parent.mkdir(parents=True,exist_ok=True)
                write_json(self.journal,{'schema':1,'updated':datetime.now(timezone.utc).isoformat(),
                    'active':asdict(self.active) if self.active else None,
                    'pending':[asdict(j) for j in self.jobs], 'results':self.results})

    @staticmethod
    def interrupted(directory):
        rows=[]
        for path in Path(directory).glob('*.json'):
            try:
                data=json.loads(path.read_text(encoding='utf-8'))
                if data.get('schema')==1 and (data.get('active') or data.get('pending')):
                    rows.append({'path':str(path),**data})
            except (ValueError,OSError):continue
        return rows

    def move_journal(self,target):
        target=Path(target)
        with self.lock:
            old=self.journal
            if not old or old==target:return
            self.journal=target
            try:self._save()
            except Exception:self.journal=old;raise
            if old.exists():write_json(old,{'schema':1,'active':None,'pending':[],'results':[],'moved_to':str(target)})

    def add(self, job):
        with self.lock:
            self.jobs.append(job)
            try:self._save()
            except Exception:self.jobs.pop();raise

    def run(self, execute, report):
        self.cancel.clear()
        while not self.cancel.is_set():
            with self.lock:
                if not self.jobs:
                    break
                job = self.jobs.popleft()
                self.active=job
                self._save()  # Durable checkpoint precedes any device action.
            report(f"{job.serial}: {job.action}")
            try:
                value = execute(job)
                result = {"id":job.id,"serial": job.serial, "action": job.action, "status": "complete", "result": str(value)}
            except Exception as exc:
                result = {"id":job.id,"serial": job.serial, "action": job.action, "status": "failed", "error": str(exc)}
                if isinstance(exc, (InfrastructureError, FileNotFoundError, OSError)):
                    self.cancel.set()
                    report('Lỗi hạ tầng PC/ADB; dừng các tác vụ chưa bắt đầu.')
            with self.lock:
                self.results.append(result)
                self.active=None
                try:self._save()
                except OSError as exc:
                    result['status']='failed'
                    result['error']='Tác vụ đã kết thúc nhưng không lưu được checkpoint. Kiểm tra máy, không chạy lại phần ghi: '+str(exc)
                    self.cancel.set()
            report(str(result))
        if self.cancel.is_set():
            with self.lock:
                self.jobs.clear()
                try:self._save()
                except OSError as exc:report('Không lưu được checkpoint dừng: '+str(exc))
            report("Đã hủy các tác vụ chưa bắt đầu; giao dịch đang ghi được hoàn tất trước khi dừng.")
