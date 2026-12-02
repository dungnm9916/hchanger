"""One bounded stdin RPC to cmd otistx; no legacy fallback or automatic retry."""
from __future__ import annotations

import math
import subprocess
import threading

from .adb import Adb, InfrastructureError, identifier
from .otistx_protocol import MAX_BYTES, decode


class ControlOutcomeUnknown(InfrastructureError):
    """The remote operation may have run; recover through its original operation ID."""


def _exchange_process(command: list[str], payload: bytes, timeout: float) -> str:
    """Bound pipes while writing stdin concurrently, so a blocked peer cannot defeat timeout."""
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as error:
        raise InfrastructureError("Không khởi chạy được ADB; chưa gửi yêu cầu ProfileService") from error
    output, diagnostic = bytearray(), bytearray()
    failures: list[str] = []
    lock = threading.Lock()

    def stop(reason: str) -> None:
        with lock:
            failures.append(reason)
        try:
            process.kill()
        except OSError:
            pass

    def receive(stream, destination: bytearray, limit: int, name: str) -> None:
        try:
            with stream:
                while True:
                    chunk = stream.read(65536)
                    if not chunk:
                        return
                    remaining = limit - len(destination)
                    destination.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        stop(name + " vượt hạn mức")
                        return
        except (OSError, ValueError):
            stop(name + " lỗi đọc")

    def send() -> None:
        try:
            with process.stdin:
                if process.stdin.write(payload) != len(payload):
                    stop("stdin chưa gửi đủ")
                    return
                process.stdin.flush()
        except (OSError, ValueError):
            stop("stdin lỗi truyền")

    workers = [
        threading.Thread(target=receive, args=(process.stdout, output, MAX_BYTES + 1, "stdout"), daemon=True),
        threading.Thread(target=receive, args=(process.stderr, diagnostic, 8192, "stderr"), daemon=True),
        threading.Thread(target=send, daemon=True),
    ]
    for worker in workers:
        worker.start()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop("hết thời gian chờ")
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            failures.append("ADB chưa kết thúc")
    for worker in workers:
        worker.join(timeout=1)
    if any(worker.is_alive() for worker in workers):
        failures.append("kênh truyền chưa đóng")
    if (process.returncode == 20 and not output
            and bytes(diagnostic).strip() == b"cmd: Can't find service: otistx"
            and not failures):
        raise InfrastructureError("ROM chưa đăng ký ProfileService (otistx); chưa thực hiện yêu cầu")
    if failures or process.returncode != 0:
        details = "; ".join(failures) or "ADB exit " + str(process.returncode)
        hint = bytes(diagnostic).decode("utf-8", "replace").strip()
        raise ControlOutcomeUnknown(
            "ProfileService chưa sẵn sàng hoặc kết quả chưa xác định; không tự gửi lại. "
            + details + (": " + hint if hint else "")
        )
    wire = bytes(output)
    if not wire.endswith(b"\n") or len(wire) <= 1:
        raise ControlOutcomeUnknown("Phản hồi ProfileService thiếu khung kết thúc; không tự gửi lại")
    try:
        response = wire[:-1].decode("utf-8", "strict")
        decode(response)
    except (UnicodeError, ValueError) as error:
        raise ControlOutcomeUnknown("Phản hồi ProfileService không hợp lệ; không tự gửi lại") from error
    return response


class AdbProfileTransport:
    def __init__(self, adb: Adb, serial: str, *, timeout: float = 30):
        identifier(serial)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 120:
            raise ValueError("Control timeout phải trong khoảng (0,120] giây")
        self.adb, self.serial, self.timeout = adb, serial, float(timeout)

    def __call__(self, request: str) -> str:
        # Invalid requests never start an RPC. Existing Client retains all envelope/idempotency guards.
        decode(request)
        payload = request.encode("utf-8", "strict")
        transport = identifier(self.adb.transport(self.serial))
        # JSON never appears in a shell argument; supports the full existing UTF-8 budget.
        command = [self.adb.exe, "-s", transport, "shell", "-T", "cmd", "otistx", "execute"]
        return _exchange_process(command, payload, self.timeout)
