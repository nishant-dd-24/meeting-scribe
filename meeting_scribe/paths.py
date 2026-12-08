"""Path helpers that behave identically in dev mode and in a PyInstaller --onedir build."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME

# FOLDERID_Desktop. Resolving it through the shell API handles OneDrive-redirected desktops.
_FOLDERID_DESKTOP = "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder that holds MeetingScribe.exe (frozen) or the repository root (dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """Folder that holds bundled read-only resources (PyInstaller's _internal in frozen mode)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return app_dir()


def models_dir() -> Path:
    """Locate the bundled ``models/`` folder.

    Search order: $MEETINGSCRIBE_MODELS_DIR, next to the exe / repo root, then inside the
    PyInstaller resource folder. The first candidate that exists wins. If none exists, return
    the preferred location so error messages point somewhere sensible.
    """
    candidates: list[Path] = []
    override = os.environ.get("MEETINGSCRIBE_MODELS_DIR")
    if override:
        candidates.append(Path(override))
    candidates.append(app_dir() / "models")
    candidates.append(resource_dir() / "models")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def user_data_dir() -> Path:
    """Writable per-user folder for logs and settings (%LOCALAPPDATA%\\MeetingScribe)."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        path = Path(base) / APP_NAME
    elif sys.platform == "win32":
        path = Path.home() / "AppData" / "Local" / APP_NAME
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = Path.home()
    return path


def crash_log_path() -> Path:
    return user_data_dir() / "crash.log"


def app_log_path() -> Path:
    return user_data_dir() / "app.log"


def settings_path() -> Path:
    return user_data_dir() / "settings.json"


def _windows_desktop() -> Path | None:
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        folder_id = GUID.from_buffer_copy(uuid.UUID(_FOLDERID_DESKTOP).bytes_le)
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        fn = shell32.SHGetKnownFolderPath
        fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        fn.restype = ctypes.HRESULT  # raises OSError on failure
        out = ctypes.c_wchar_p()
        fn(ctypes.byref(folder_id), 0, None, ctypes.byref(out))
        try:
            return Path(out.value) if out.value else None
        finally:
            ole32.CoTaskMemFree(out)
    except Exception:  # noqa: BLE001 - any failure falls back to ~/Desktop
        return None


def desktop_dir() -> Path:
    if sys.platform == "win32":
        desktop = _windows_desktop()
        if desktop and desktop.is_dir():
            return desktop
    fallback = Path.home() / "Desktop"
    return fallback if fallback.is_dir() else Path.home()


def notes_root() -> Path:
    return desktop_dir() / "Meeting_Notes"
