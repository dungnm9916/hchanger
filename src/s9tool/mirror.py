from __future__ import annotations
import os
import subprocess
import uuid
from pathlib import Path
from .adb import DeviceError, identifier

class Mirrors:
    """Own only the scrcpy processes launched by this HChanger instance."""
    def __init__(self, executable, adb, logs,*,settings_root=None):
        self.exe=Path(executable).resolve(); self.adb=adb; self.logs=Path(logs)
        self.settings_root=settings_root
        self.sessions={}

    def running(self, serial):
        session=self.sessions.get(serial)
        return bool(session and session['process'].poll() is None)

    def start(self, serial):
        identifier(serial)
        if self.running(serial): return self.sessions[serial]['log']
        self.stop(serial)
        from .mirror_options import load,DEFAULT
        arguments=load(self.settings_root) if self.settings_root is not None else DEFAULT
        info=self.adb.inspect(serial)
        if info['twrp'] or info['api'] != '32': raise DeviceError('Mirror cần S9 đang chạy Android API 32')
        # scrcpy is a separate process and cannot resolve Adb's logical aliases.
        transport=info.get('transport_serial') or self.adb.transport(serial)
        identifier(transport)
        if not self.exe.is_file() or not (self.exe.parent/'scrcpy-server').is_file():
            raise FileNotFoundError('Thiếu bộ scrcpy; kiểm tra data/scrcpy')
        self.logs.mkdir(parents=True,exist_ok=True)
        log=self.logs/f'mirror-{serial}-{uuid.uuid4().hex[:8]}.log'
        stream=log.open('wb'); env=os.environ.copy(); env['ADB']=self.adb.exe
        env['SCRCPY_SERVER_PATH']=str(self.exe.parent/'scrcpy-server')
        try:
            process=subprocess.Popen([str(self.exe),'--serial',transport,'--no-audio',*arguments,
                '--window-title=HChanger — '+serial],cwd=self.exe.parent,env=env,
                stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except Exception:
            stream.close(); raise
        self.sessions[serial]={'process':process,'stream':stream,'log':log}
        return log

    def stop(self, serial):
        session=self.sessions.pop(serial,None)
        if not session:return
        process=session['process']
        try:
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=3)
                except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=3)
        finally: session['stream'].close()

    def stop_all(self):
        for serial in list(self.sessions):self.stop(serial)
