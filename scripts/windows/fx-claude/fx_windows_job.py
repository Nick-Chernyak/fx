"""Start a CLI process tree in a Windows kill-on-close Job."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_size = ctypes.c_size_t


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", _size),
        ("MaximumWorkingSetSize", _size), ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", _size), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", _size), ("JobMemoryLimit", _size),
                ("PeakProcessMemoryUsed", _size), ("PeakJobMemoryUsed", _size)]


def _function(name, result, *args):
    fn = getattr(_kernel, name)
    fn.argtypes = args
    fn.restype = result
    return fn


_create = _function("CreateJobObjectW", wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR)
_configure = _function("SetInformationJobObject", wintypes.BOOL, wintypes.HANDLE,
                       ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
_assign = _function("AssignProcessToJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE)
_close = _function("CloseHandle", wintypes.BOOL, wintypes.HANDLE)


class Job:
    def __init__(self):
        self.handle = _create(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _configure(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def close(self):
        if self.handle:
            _close(self.handle)
            self.handle = None

    def start(self, args, **kwargs):
        # The worker waits for one byte. Its CLI cannot start until it belongs
        # to the job, so cancellation also covers grandchildren created at startup.
        worker = [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()), *args]
        proc = subprocess.Popen(worker, creationflags=subprocess.CREATE_NO_WINDOW, **kwargs)
        try:
            if not _assign(self.handle, int(proc._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
            proc.stdin.write(b"!")
            proc.stdin.flush()
        except BaseException:
            proc.kill()
            proc.wait()
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()
            raise
        return proc


if __name__ == "__main__":
    # Read through the raw stream: the command inherits every subsequent byte.
    if sys.stdin.buffer.raw.read(1) != b"!":
        sys.exit(1)
    try:
        sys.exit(subprocess.call(sys.argv[1:], stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr))
    except OSError:
        sys.exit(1)
