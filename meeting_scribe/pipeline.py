"""Recording -> transcript.txt + prompt.txt. Shared by the GUI and the CI self-test."""

from __future__ import annotations

import logging
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import __version__
from .models import get_option
from .output import delete_files, write_text
from .prompt import build_prompt, format_duration
from .transcriber import SPEAKER_LABELS, Segment, Transcriber, drop_echo_duplicates, format_transcript, merge_segments

log = logging.getLogger(__name__)

StatusCallback = Callable[[str], None]
ProgressCallback = Callable[[float], None]

CHANNEL_FILES = (("mic", "mic.wav"), ("system", "system.wav"))


@dataclass
class SessionResult:
    session_dir: Path
    transcript_path: Path
    prompt_path: Path
    prompt_text: str
    segment_count: int
    audio_deleted: bool
    warnings: list[str] = field(default_factory=list)


def wav_seconds(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    except (OSError, wave.Error, EOFError):
        return 0.0


def generate_session_outputs(
    transcriber: Transcriber,
    model_key: str,
    session_dir: Path,
    started_at: datetime,
    delete_audio: bool,
    status: StatusCallback = lambda _m: None,
    progress: ProgressCallback = lambda _p: None,
) -> SessionResult:
    warnings: list[str] = []
    option = get_option(model_key)

    inputs = [(label, session_dir / name) for label, name in CHANNEL_FILES]
    inputs = [(label, path, wav_seconds(path)) for label, path in inputs if path.is_file()]
    usable = [(label, path, secs) for label, path, secs in inputs if secs >= 0.5]
    duration = max((secs for _, _, secs in inputs), default=0.0)

    segments: list[list[Segment]] = []
    if usable:
        status(f"Loading the {option.label.split(' (')[0]} model (this can take a moment)...")
        progress(0.0)
        transcriber.load(model_key)

        total = sum(secs for _, _, secs in usable) or 1.0
        done = 0.0
        for label, path, secs in usable:
            who = "your microphone" if label == "mic" else "the other side"
            status(f"Translating {who} to English... (this happens after every call)")
            base, weight = done, secs / total

            def _report(fraction: float, base=base, weight=weight) -> None:
                progress(min(1.0, base + fraction * weight))

            segments.append(transcriber.transcribe_file(model_key, path, SPEAKER_LABELS[label], _report))
            done += weight
    else:
        warnings.append("The recording was empty or too short to transcribe.")

    merged = drop_echo_duplicates(merge_segments(*segments))
    transcript_body = format_transcript(merged)

    status("Saving transcript and prompt...")
    header = (
        f"Meeting transcript - {started_at:%d %B %Y, %H:%M} - duration {format_duration(duration)}\n"
        f"Translated to English offline by MeetingScribe {__version__} ({option.key} model).\n"
        "[Me] = my microphone, [Other] = the other side of the call.\n\n"
    )
    transcript_path = session_dir / "transcript.txt"
    prompt_path = session_dir / "prompt.txt"
    prompt_text = build_prompt(transcript_body if merged else "", started_at, duration)
    write_text(transcript_path, header + transcript_body)
    write_text(prompt_path, prompt_text)

    audio_deleted = False
    if delete_audio:
        failed = delete_files([path for _, path, _ in inputs])
        audio_deleted = not failed
        if failed:
            warnings.append("Some audio files could not be deleted: " + ", ".join(p.name for p in failed))

    progress(1.0)
    return SessionResult(
        session_dir=session_dir,
        transcript_path=transcript_path,
        prompt_path=prompt_path,
        prompt_text=prompt_text,
        segment_count=len(merged),
        audio_deleted=audio_deleted,
        warnings=warnings,
    )
