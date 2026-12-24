"""Starts and stops ACE-Step's ace-server for Song Maker.

It runs only while it is used: the page starts it, and it ends when the page stops it, after some idle
minutes, or together with this backend. The command line is fixed; nothing from a request goes into it.
"""
import atexit
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

PROGRAM = Path(os.environ.get("ACE_STEP_PROGRAM", r"F:\acestep.cpp\build-vulkan\Release\ace-server.exe"))
MODELS = Path(os.environ.get("ACE_STEP_MODELS", r"F:\Models\ACE-Step-1.5"))
LOG = Path(tempfile.gettempdir()) / "ai-music-ace-server.log"
IDLE_SECONDS = 15 * 60
START_SECONDS = 30


class StartError(Exception):
    pass


def _end_with_this_process(process: subprocess.Popen):
    """Windows ends the program when the returned job handle closes, so even a killed backend leaves nothing behind."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoCounters", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [w.LPVOID, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.CloseHandle.argtypes = [w.HANDLE]
    job, limits = k.CreateJobObjectW(None, None), Extended()
    limits.Basic.LimitFlags = 0x2000                    # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (job and k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and k.AssignProcessToJobObject(job, int(process._handle))):
        error = ctypes.WinError(ctypes.get_last_error())
        if job:
            k.CloseHandle(job)
        raise error
    return lambda: k.CloseHandle(job)


class AceProgram:
    def __init__(self, url: str, program: Path = PROGRAM, models: Path = MODELS):
        address = urlsplit(url)
        self.local = address.hostname in ("127.0.0.1", "localhost")
        self.port = address.port or 80
        self.program, self.models = program, models
        self._process = self._release = None
        self._lock = threading.Lock()
        self.used = time.monotonic()
        atexit.register(self.stop)

    @property
    def owned(self) -> bool:
        """Whether the running engine is the one this app started: only that one is ever stopped."""
        return self._process is not None and self._process.poll() is None

    @property
    def installed(self) -> bool:
        return self.local and self.program.is_file() and self.models.is_dir()

    def start(self, answers, busy) -> None:
        """Returns when `answers()` is true. `busy()` tells whether a song is being made."""
        with self._lock:
            if answers():
                return
            if not self.local:
                raise StartError("ACE_STEP_URL is another computer: start ACE-Step there")
            for path, there in ((self.program, self.program.is_file()), (self.models, self.models.is_dir())):
                if not there:
                    raise StartError(f"ACE-Step cannot be started: {path} is missing (see the README)")
            self._end()
            with socket.socket() as s:
                s.settimeout(1)
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    raise StartError(f"Port {self.port} is used by another program")
            with LOG.open("wb") as log:
                self._process = subprocess.Popen(
                    [str(self.program), "--host", "127.0.0.1", "--port", str(self.port), "--models", str(self.models)],
                    cwd=self.program.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                self._release = _end_with_this_process(self._process)
                deadline = time.monotonic() + START_SECONDS
                while not answers():
                    if self._process.poll() is not None or time.monotonic() > deadline:
                        raise StartError(f"ACE-Step did not start. {LOG} shows why.")
                    time.sleep(0.2)
            except BaseException:
                self._end()
                raise
            self.used = time.monotonic()
            threading.Thread(target=self._watch, args=(self._process, busy), daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._end()

    def _end(self) -> None:
        process, release = self._process, self._release
        self._process = self._release = None
        if process and process.poll() is None:
            process.terminate()
            process.wait(10)
        if release:
            release()

    def _watch(self, process, busy) -> None:
        while True:
            time.sleep(min(30, IDLE_SECONDS / 4))
            with self._lock:
                if self._process is not process:
                    return
                if busy():
                    self.used = time.monotonic()
                elif time.monotonic() - self.used > IDLE_SECONDS or process.poll() is not None:
                    self._end()
                    return
