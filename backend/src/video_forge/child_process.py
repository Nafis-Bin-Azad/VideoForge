"""Engine processes must not outlive the studio, even when it is ended hard and no cleanup code runs."""
import ctypes
import logging
import subprocess
import sys

logger = logging.getLogger(__name__)
_job = None


def _kill_with_us():
    """One Windows job object. The system ends everything in it when this process, and with it the last handle, is gone."""
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("i", ctypes.c_size_t), ("j", ctypes.c_size_t),
                    ("k", ctypes.c_size_t), ("l", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise ctypes.WinError(ctypes.get_last_error())
    return kernel, job


def tie(process: subprocess.Popen) -> subprocess.Popen:
    """Bind a child, and what it starts, to the life of this process. A failure is logged and changes nothing else."""
    global _job
    if sys.platform != "win32":
        return process
    try:
        _job = _job or _kill_with_us()
        kernel, job = _job
        if not kernel.AssignProcessToJobObject(job, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Engine process %s could not be tied to the studio: %s", process.pid, exc)
    return process
