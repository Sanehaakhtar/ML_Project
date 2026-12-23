"""Runs the analysis queue: one scenario at a time, each in its own process.

The queue is the run folders themselves (status.json says queued, running, done, failed or
cancelled), so it survives a restart of the app. A run that was running when the app stopped
is marked failed on the next start.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import subprocess
import sys
import threading

from aabflow import runs

log = logging.getLogger(__name__)
IS_WINDOWS = os.name == "nt"


def _popen_kwargs() -> dict:
    """Cross-platform process-group isolation flags for subprocess.Popen."""
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)}
    return {"start_new_session": True}


def _terminate_tree(proc: subprocess.Popen, *, force: bool = False) -> None:
    """Terminate a child process and its descendants on both Windows and POSIX."""
    if proc.poll() is not None:
        return
    if IS_WINDOWS:
        cmd = ["taskkill", "/T", "/PID", str(proc.pid)]
        if force:
            cmd.insert(1, "/F")
        with contextlib.suppress(OSError):
            subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.kill() if force else proc.terminate()
    else:
        sig = signal.SIGKILL if force else signal.SIGTERM
        with contextlib.suppress(ProcessLookupError, OSError):
            os.killpg(proc.pid, sig)


def status(run_id: str) -> dict:
    f = runs.RUNS / run_id / "status.json"
    if not f.exists():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        log.warning("Ignoring corrupt status file %s", f)
        return {}


def alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if IS_WINDOWS:
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class Queue:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.current: str | None = None
        self.thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._cancelled: set[str] = set()

    def start(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self._stop.clear()
            for r in runs.listing():
                st = r["status"]
                if st.get("state") == "running" and not alive(st.get("pid")):
                    runs.Status(runs.RUNS / r["id"]).write(
                        state="failed", message="Stopped when the app restarted. Run it again."
                    )
            self.thread = threading.Thread(target=self.loop, daemon=True, name="aabflow-runs")
            self.thread.start()

    def next(self) -> str | None:
        queued = [r for r in runs.listing() if r["status"].get("state") == "queued"]
        queued.sort(key=lambda r: r["config"].get("created", 0))
        return queued[0]["id"] if queued else None

    def loop(self) -> None:
        while not self._stop.is_set():
            try:
                rid = self.next()
                if rid is None:
                    self._stop.wait(1.0)
                    continue
                d = runs.RUNS / rid
                proc: subprocess.Popen | None = None
                with contextlib.ExitStack() as stack:
                    with self.lock:
                        if self._stop.is_set():
                            break
                        if (
                            not d.exists()
                            or rid in self._cancelled
                            or status(rid).get("state") != "queued"
                        ):
                            self._cancelled.discard(rid)
                            continue
                        env = runs.env_for(rid)
                        env.setdefault("PYTHONUTF8", "1")
                        log_file = stack.enter_context(open(d / "log.txt", "w", encoding="utf-8"))
                        proc = subprocess.Popen(
                            [sys.executable, "-m", "aabflow.cli", "run", rid],
                            env=env,
                            stdout=log_file,
                            stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL,
                            **_popen_kwargs(),
                        )
                        self.proc, self.current = proc, rid
                    try:
                        code = proc.wait()
                    finally:
                        with self.lock:
                            was_cancelled = rid in self._cancelled
                            self._cancelled.discard(rid)
                            self.proc, self.current = None, None
                if not was_cancelled and not self._stop.is_set() and d.exists():
                    st = status(rid)
                    if code != 0 and st.get("state") not in ("failed", "cancelled"):
                        runs.Status(d).write(
                            state="failed", message=f"The run stopped (exit {code}). See log.txt."
                        )
            except Exception:
                log.exception("Unexpected error in analysis queue loop")
                self._stop.wait(1.0)

    def cancel(self, run_id: str) -> None:
        with self.lock:
            self._cancelled.add(run_id)
            if self.current == run_id and self.proc:
                _terminate_tree(self.proc, force=False)
        d = runs.RUNS / run_id
        if d.exists():
            runs.Status(d).write(state="cancelled", message="Cancelled")

    def shutdown(self, timeout: float = 3.0) -> None:
        """Stop the queue loop and terminate any running scenario process group."""
        self._stop.set()
        with self.lock:
            proc = self.proc
            cur = self.current
            if cur is not None:
                self._cancelled.add(cur)
        if proc is not None and proc.poll() is None:
            _terminate_tree(proc, force=False)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _terminate_tree(proc, force=True)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=1.0)
        t = self.thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)


QUEUE = Queue()
