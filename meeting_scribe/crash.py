"""Global crash handling: every unhandled exception goes to crash.log and the user sees a friendly popup."""

from __future__ import annotations

import faulthandler
import logging
import platform
import sys
import threading
import traceback
from datetime import datetime
from types import TracebackType

from . import APP_NAME, __version__
from .paths import app_log_path, crash_log_path

log = logging.getLogger(__name__)

_lock = threading.Lock()
_popups_shown = 0
_MAX_POPUPS = 3  # do not bury the user in dialogs if something fails in a loop
_fault_file = None  # kept open for faulthandler (native crashes in CTranslate2/PortAudio)
_popups_enabled = True


def disable_popups() -> None:
    """Headless runs (CI self-test) must never block on a modal dialog."""
    global _popups_enabled
    _popups_enabled = False


def _redirect_missing_streams() -> None:
    """With --noconsole, sys.stdout/stderr are None. Libraries that print (tqdm, warnings)
    would crash, so send them to app.log instead."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        stream = open(app_log_path(), "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        import io

        stream = io.StringIO()
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def setup_logging() -> None:
    _redirect_missing_streams()
    handlers: list[logging.Handler] = []
    try:
        handlers.append(logging.FileHandler(app_log_path(), encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s",
        handlers=handlers or None,
        force=True,
    )


def write_crash_log(exc_type, exc, tb: TracebackType | None, where: str = "") -> str:
    """Append a traceback to crash.log and return the path it was written to."""
    path = crash_log_path()
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    header = (
        f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} | {APP_NAME} {__version__} | "
        f"Python {platform.python_version()} | {platform.platform()} | {where or 'main'} =====\n"
    )
    try:
        with _lock, open(path, "a", encoding="utf-8") as fh:
            fh.write(header + text)
    except OSError:
        pass
    log.error("Unhandled exception in %s:\n%s", where or "main", text)
    return str(path)


def show_error_popup(title: str, message: str) -> None:
    """Thread-safe error dialog. Uses the native Win32 MessageBox so it works from any thread,
    even when Tk is busy or not running."""
    if sys.platform == "win32":
        try:
            import ctypes

            MB_OK, MB_ICONERROR, MB_SETFOREGROUND, MB_TOPMOST = 0x0, 0x10, 0x10000, 0x40000
            ctypes.windll.user32.MessageBoxW(
                None, message, title, MB_OK | MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST
            )
            return
        except Exception:  # noqa: BLE001
            pass
    if threading.current_thread() is threading.main_thread():
        try:
            import tkinter
            from tkinter import messagebox

            root = tkinter._default_root or tkinter.Tk()  # type: ignore[attr-defined]
            if root is not tkinter._default_root:  # type: ignore[attr-defined]
                root.withdraw()
            messagebox.showerror(title, message, parent=root)
            return
        except Exception:  # noqa: BLE001
            pass
    print(f"{title}: {message}", file=sys.stderr)


def report_exception(exc_type, exc, tb, where: str = "") -> None:
    """Log the exception to crash.log and tell the user where the log is."""
    global _popups_shown
    if exc_type is not None and issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
        return
    path = write_crash_log(exc_type, exc, tb, where)
    with _lock:
        if not _popups_enabled or _popups_shown >= _MAX_POPUPS:
            return
        _popups_shown += 1
    show_error_popup(
        f"{APP_NAME} - Something went wrong",
        "Sorry, MeetingScribe ran into an unexpected problem.\n\n"
        f"What happened: {exc}\n\n"
        "Any audio recorded so far has been kept in your Desktop\\Meeting_Notes folder.\n\n"
        "A technical report was saved here (please send it to whoever set up this app):\n"
        f"{path}",
    )


def _sys_hook(exc_type, exc, tb) -> None:
    report_exception(exc_type, exc, tb, "main thread")


def _thread_hook(args: threading.ExceptHookArgs) -> None:
    name = args.thread.name if args.thread else "unknown thread"
    report_exception(args.exc_type, args.exc_value, args.exc_traceback, f"thread {name}")


def install() -> None:
    """Install logging, sys.excepthook, threading.excepthook and faulthandler."""
    global _fault_file
    setup_logging()
    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    try:
        _fault_file = open(crash_log_path(), "a", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(file=_fault_file, all_threads=True)
    except (OSError, ValueError, RuntimeError):
        pass
    log.info("%s %s starting (Python %s, %s)", APP_NAME, __version__, platform.python_version(), platform.platform())
