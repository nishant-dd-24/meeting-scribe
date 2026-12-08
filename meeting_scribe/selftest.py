"""Headless self-test, run by CI against the *frozen* build to prove every native piece
(CTranslate2, onnxruntime VAD, PyAV decoding, PortAudio, Tk) actually loads.

Usage: MeetingScribe.exe --selftest --report report.json [--audio speech.wav]
                                     [--expect word ...] [--models small,medium,large-v3]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import __version__
from .models import MODEL_OPTIONS, is_installed, missing_files
from .paths import app_dir, is_frozen, models_dir
from .pipeline import generate_session_outputs
from .transcriber import Transcriber


def _check(report: dict, name: str, fn) -> bool:
    started = time.time()
    try:
        detail = fn()
        report["checks"][name] = {"ok": True, "detail": detail, "seconds": round(time.time() - started, 1)}
        return True
    except Exception as exc:  # noqa: BLE001
        report["checks"][name] = {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        }
        return False


def _required_models(spec: str) -> list[str]:
    """'small,medium' -> ['small', 'medium']; 'none' -> [] (app-only check, no models needed)."""
    return [m for m in spec.split(",") if m and m != "none"]


def run_selftest(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="MeetingScribe --selftest")
    parser.add_argument("--report", required=True)
    parser.add_argument("--audio", help="speech WAV to transcribe as both mic and system channel")
    parser.add_argument("--expect", nargs="*", default=[], help="words that must appear in the transcript")
    parser.add_argument("--models", default="small,medium,large-v3", help="models that must load, or 'none'")
    parser.add_argument("--transcribe-model", default="small")
    args = parser.parse_args(argv)

    root = models_dir()
    report: dict = {
        "version": __version__,
        "frozen": is_frozen(),
        "app_dir": str(app_dir()),
        "models_dir": str(root),
        "checks": {},
    }

    def imports():
        import av
        import ctranslate2
        import faster_whisper
        import onnxruntime
        import tkinter

        tk_root = tkinter.Tk()
        tk_root.withdraw()
        tk_root.destroy()
        return {
            "faster_whisper": faster_whisper.__version__,
            "ctranslate2": ctranslate2.__version__,
            "onnxruntime": onnxruntime.__version__,
            "av": av.__version__,
        }

    def audio_backend():
        if sys.platform != "win32":
            return "skipped (not Windows)"
        from .audio import probe_devices

        return probe_devices()

    def model_files():
        found = {}
        for option in MODEL_OPTIONS:
            model_dir = root / option.key
            found[option.key] = {
                "installed": is_installed(root, option.key),
                "missing": missing_files(model_dir) if model_dir.is_dir() else ["folder"],
                "mb": round(sum(p.stat().st_size for p in model_dir.glob("*")) / 1e6) if model_dir.is_dir() else 0,
            }
        required = _required_models(args.models)
        bad = [m for m in required if not found.get(m, {}).get("installed")]
        if bad:
            raise RuntimeError(f"models not installed: {bad}: {found}")
        return found

    ok = True
    ok &= _check(report, "imports", imports)
    ok &= _check(report, "audio_backend", audio_backend)
    ok &= _check(report, "model_files", model_files)

    transcriber = Transcriber(root)
    for key in _required_models(args.models):
        ok &= _check(report, f"load_{key}", lambda key=key: (transcriber.load(key), "loaded")[1])

    if args.audio:

        def pipeline():
            work = Path(tempfile.mkdtemp(prefix="ms_selftest_"))
            try:
                shutil.copy(args.audio, work / "mic.wav")
                shutil.copy(args.audio, work / "system.wav")
                result = generate_session_outputs(
                    transcriber, args.transcribe_model, work, datetime.now(), delete_audio=True
                )
                transcript = result.transcript_path.read_text(encoding="utf-8-sig")
                prompt = result.prompt_path.read_text(encoding="utf-8-sig")
                lowered = transcript.lower()
                missing = [w for w in args.expect if w.lower() not in lowered]
                if missing:
                    raise AssertionError(f"expected words {missing} not in transcript:\n{transcript}")
                if "[Other]" not in transcript or "## Action Items" not in prompt:
                    raise AssertionError("transcript/prompt format wrong")
                if (work / "mic.wav").exists() or (work / "system.wav").exists():
                    raise AssertionError("wav files were not deleted")
                return {"transcript": transcript, "segments": result.segment_count}
            finally:
                shutil.rmtree(work, ignore_errors=True)

        ok &= _check(report, "pipeline_translate", pipeline)

    report["ok"] = bool(ok)
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if ok else 1
