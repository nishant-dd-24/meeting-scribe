"""Session folders, file writing, clipboard and Notepad hand-off."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from .paths import notes_root

log = logging.getLogger(__name__)

SESSION_FORMAT = "%Y-%m-%d_%H-%M-%S"


def session_dir_for(started_at: datetime, root: Path | None = None) -> Path:
    """Desktop\\Meeting_Notes\\YYYY-MM-DD_HH-MM-SS (with a numeric suffix if it already exists)."""
    root = root or notes_root()
    base = root / started_at.strftime(SESSION_FORMAT)
    candidate, n = base, 2
    while candidate.exists():
        candidate = base.with_name(f"{base.name}_{n}")
        n += 1
    return candidate


def write_text(path: Path, text: str) -> None:
    """Write UTF-8 with BOM and CRLF line endings so every Notepad version shows it correctly."""
    path.parent.mkdir(parents=True, exist_ok=True)
    normalised = text.replace("\r\n", "\n")
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as fh:
        fh.write(normalised)


def delete_files(paths: list[Path]) -> list[Path]:
    """Delete files, returning the ones that could not be removed."""
    failed = []
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not delete %s: %s", path, exc)
            failed.append(path)
    return failed


def _copy_windows(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    data = text.replace("\r\n", "\n").replace("\n", "\r\n")
    buf = ctypes.create_unicode_buffer(data)
    size = ctypes.sizeof(buf)

    for _ in range(20):  # another app may hold the clipboard briefly
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("Clipboard is busy")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(ptr, buf, size)
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())
        # On success the system owns `handle`; it must not be freed.
    finally:
        user32.CloseClipboard()


def copy_to_clipboard(text: str, tk_root=None) -> bool:
    """Copy text to the clipboard; the content stays after MeetingScribe exits."""
    if sys.platform == "win32":
        try:
            _copy_windows(text)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Win32 clipboard copy failed, trying Tk: %s", exc)
    if tk_root is not None:
        try:
            tk_root.clipboard_clear()
            tk_root.clipboard_append(text)
            tk_root.update()
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Tk clipboard copy failed: %s", exc)
    return False


def open_in_notepad(path: Path) -> bool:
    try:
        if sys.platform == "win32":
            subprocess.Popen(["notepad.exe", str(path)], close_fds=True)  # noqa: S603,S607
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-t", str(path)])  # noqa: S603,S607
        else:
            subprocess.Popen(["xdg-open", str(path)])  # noqa: S603,S607
        return True
    except OSError as exc:
        log.warning("Could not open %s: %s", path, exc)
        return False


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])  # noqa: S603,S607
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603,S607
