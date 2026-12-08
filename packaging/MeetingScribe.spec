# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: --onedir, --noconsole build of MeetingScribe.
#
# Build from the repository root:   pyinstaller packaging/MeetingScribe.spec --noconfirm
#
# The Whisper models are NOT part of this spec (2.6 GB through PyInstaller's analysis is slow).
# CI moves models/ next to MeetingScribe.exe afterwards (dist/MeetingScribe/models), which is
# exactly where meeting_scribe.paths.models_dir() looks in frozen mode.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - SPECPATH is injected by PyInstaller

datas = [(str(ROOT / "assets" / "icon.ico"), "assets")]
datas += collect_data_files("faster_whisper")  # Silero VAD .onnx asset
datas += collect_data_files("onnxruntime")
datas += collect_data_files("av")

binaries = []
for pkg in ("ctranslate2", "onnxruntime", "pyaudiowpatch", "av", "tokenizers"):
    binaries += collect_dynamic_libs(pkg)

# The VC++ runtime ctranslate2/onnxruntime link against. Bundling it means the user's PC
# does not need the "Microsoft Visual C++ Redistributable" installed.
system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
for dll in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll",
            "vcomp140.dll", "concrt140.dll"):
    if (system32 / dll).is_file():
        binaries.append((str(system32 / dll), "."))

hiddenimports = collect_submodules("faster_whisper") + ["pyaudiowpatch", "ctranslate2", "onnxruntime", "av"]

a = Analysis(
    [str(ROOT / "MeetingScribe.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["torch", "tensorflow", "transformers", "matplotlib", "IPython", "pytest", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MeetingScribe",
    console=False,  # --noconsole
    disable_windowed_traceback=False,
    upx=False,  # UPX-packed binaries trigger far more antivirus false positives
    icon=str(ROOT / "assets" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MeetingScribe",
)
