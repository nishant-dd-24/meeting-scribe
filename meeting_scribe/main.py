"""Application entry point."""

from __future__ import annotations

import sys

from . import APP_NAME, crash

_MUTEX_NAME = "MeetingScribe.SingleInstance"  # also Inno Setup AppMutex
_mutex_handle = None


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-DPI laptops
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def _already_running() -> bool:
    """Named mutex so a second double-click does not start a second recorder."""
    global _mutex_handle
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        ERROR_ALREADY_EXISTS = 183
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        _mutex_handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
        return ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    except Exception:  # noqa: BLE001
        return False


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    crash.install()

    if argv and argv[0] == "--selftest":
        crash.disable_popups()
        from .selftest import run_selftest

        return run_selftest(argv[1:])

    if _already_running():
        crash.show_error_popup(APP_NAME, "MeetingScribe is already open.\n\nLook for it in the taskbar.")
        return 0

    _enable_dpi_awareness()
    from .gui import run

    run()
    return 0
