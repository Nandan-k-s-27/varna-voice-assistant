"""
VARNA - Single-instance guard.

Two running copies both hear every command and both act on it: apps open
twice and typed text comes out interleaved ("hello" -> "hehlellolo").
A named Windows mutex makes sure only one copy listens. Windows releases it
automatically when the process ends, even after a crash.
"""

import ctypes
from ctypes import wintypes

from utils.logger import get_logger

log = get_logger(__name__)

# installer.iss uses the same name (AppMutex) to detect a running VARNA.
MUTEX_NAME = "VARNA_Voice_Assistant_SingleInstance"
_ERROR_ALREADY_EXISTS = 183
_ERROR_ACCESS_DENIED = 5

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


class SingleInstance:
    """Holds the mutex for as long as this object's process owns it."""

    def __init__(self, name: str = MUTEX_NAME):
        self.name = name
        self._handle = None

    def acquire(self) -> bool:
        """Return True if this is the only running copy."""
        handle = _kernel32.CreateMutexW(None, False, self.name)
        error = ctypes.get_last_error()
        if error in (_ERROR_ALREADY_EXISTS, _ERROR_ACCESS_DENIED):
            if handle:
                _kernel32.CloseHandle(handle)
            return False
        if not handle:
            # Don't lock the user out over an unexpected Windows error.
            log.warning("Could not create the instance mutex (error %d)", error)
            return True
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            _kernel32.CloseHandle(self._handle)
            self._handle = None
