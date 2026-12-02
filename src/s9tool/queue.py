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
        self.add_many([job])

    def add_many(self,jobs):
        staged=list(jobs)
        if not staged:return
        with self.lock:
            self.jobs.extend(staged)
            try:self._save()
            except Exception:
                for _ in staged:self.jobs.pop()
                raise

    def run(self, execute, report, *, reset_cancel=True):
        if reset_cancel:self.cancel.clear()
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
                if isinstance(value,dict) and value.get('verification'):
                    result['verification']=value['verification']
                if isinstance(value,dict) and value.get('transport_serial'):
                    result['transport_serial']=value['transport_serial']
                if isinstance(value,dict) and value.get('warnings'):result['warnings']=value['warnings']
                if isinstance(value,dict) and value.get('property_verification'):
                    result['property_verification']=value['property_verification']
                if isinstance(value,dict) and value.get('acceptance'):result['acceptance']=value['acceptance']
                if isinstance(value,dict):
                    milestones={key:value[key] for key in ('data_restored','profile_restored','profile_written','android_ready','api_verification') if key in value}
                    if milestones:result['completion']=milestones
            except Exception as exc:
                result = {"id":job.id,"serial": job.serial, "action": job.action, "status": "failed", "error": str(exc)}
                if isinstance(exc, (InfrastructureError, FileNotFoundError, OSError)):
                    self.cancel.set()
                    report('Lỗi hạ tầng PC/ADB; dừng các tác vụ chưa bắt đầu.')
            owner=getattr(execute,'__self__',None)
            get_log=getattr(owner,'get_job_log',None)
            if callable(get_log):
                logfile=get_log(job.id)
                if isinstance(logfile,(str,Path)) and Path(logfile).is_absolute():result['log']=str(logfile)
            with self.lock:
                self.results.append(result)
                self.active=None
                try:self._save()
                except OSError as exc:
                    result['execution_status']=result['status']
                    result['checkpoint_error']=str(exc)
                    result['status']='failed'
                    if result.get('error'):
                        result['execution_error']=result['error']
                    else:
                        result['error']='Tác vụ đã kết thúc nhưng không lưu được checkpoint. Kiểm tra máy, không chạy lại phần ghi: '+str(exc)
                    self.cancel.set()
            if result['status']=='complete':
                from .presentation import task_completion_text, change_operation_warnings
                warnings=result.get('warnings',[])
                if result['action'] in ('change','backup-change'):
                    warnings=change_operation_warnings(warnings)
                report(result['serial']+': '+task_completion_text(result['action'],warnings,result.get('verification'),
                                                                  acceptance=result.get('acceptance')))
                if warnings:
                    from .presentation import completion_warning_text
                    report(result['serial']+': '+completion_warning_text(warnings))
            else:
                from .presentation import describe_error
                problem=describe_error(result['error'])
                report(result['serial']+': '+problem.title+' · '+problem.body)
                if result.get('checkpoint_error'):report('Không lưu được checkpoint của '+result['serial']+'; kết quả thực thi được giữ riêng. Không tự chạy lại phần ghi.')
            if result.get('log'):report('Nhật ký tác vụ '+result['serial']+': '+result['log'])
        if self.cancel.is_set():
            with self.lock:
                self.jobs.clear()
                try:self._save()
                except OSError as exc:report('Không lưu được checkpoint dừng: '+str(exc))
            report("Đã hủy các tác vụ chưa bắt đầu; giao dịch đang ghi được hoàn tất trước khi dừng.")
