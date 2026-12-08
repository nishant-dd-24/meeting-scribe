"""Offline multilingual -> English transcription with faster-whisper, plus merge/formatting helpers.

The heavy ``faster_whisper`` import happens lazily so the pure helpers (and their tests)
work without it.
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .models import get_option, missing_files

log = logging.getLogger(__name__)

SPEAKER_LABELS = {"mic": "Me", "system": "Other"}

# Whisper decoding settings. translate + VAD gives one clean English transcript from mixed
# Hindi/Gujarati/English speech; condition_on_previous_text=False avoids repetition loops.
TRANSCRIBE_KWARGS = dict(
    task="translate",
    vad_filter=True,
    beam_size=5,
    condition_on_previous_text=False,
)

ProgressCallback = Callable[[float], None]


class ModelNotFoundError(RuntimeError):
    pass


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    speaker: str
    text: str


# ---------------------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------------------
def format_timestamp(seconds: float) -> str:
    """[MM:SS] style timestamp; minutes keep counting past 59 (e.g. 75:03)."""
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    return f"{minutes:02d}:{secs:02d}"


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


def drop_echo_duplicates(
    segments: list[Segment], similarity: float = 0.75, slack: float = 2.0, min_chars: int = 8
) -> list[Segment]:
    """Remove [Me] lines that are really the other side leaking from the speakers into the mic.

    Without headphones the microphone hears the call audio too, producing a near-identical
    [Me] copy of an [Other] line at (almost) the same time. Very short lines ("okay", "yes")
    are never dropped, because both sides genuinely say those.
    """
    others = [s for s in segments if s.speaker == SPEAKER_LABELS["system"]]
    if not others:
        return list(segments)
    kept: list[Segment] = []
    for seg in segments:
        if seg.speaker == SPEAKER_LABELS["mic"]:
            mine = _normalise(seg.text)
            is_echo = False
            if len(mine) < min_chars:
                kept.append(seg)
                continue
            for other in others:
                if other.start - slack <= seg.start <= other.end + slack:
                    theirs = _normalise(other.text)
                    if mine and theirs and difflib.SequenceMatcher(None, mine, theirs).ratio() >= similarity:
                        is_echo = True
                        break
            if is_echo:
                continue
        kept.append(seg)
    return kept


def merge_segments(*segment_lists: list[Segment]) -> list[Segment]:
    """Merge per-channel segments chronologically (stable: [Me] first on exact ties)."""
    merged = [s for lst in segment_lists for s in lst if s.text.strip()]
    merged.sort(key=lambda s: (s.start, s.end))
    return merged


def format_transcript(segments: list[Segment]) -> str:
    if not segments:
        return "(No speech was detected in this recording.)\n"
    return "".join(f"[{format_timestamp(s.start)}] [{s.speaker}] {s.text.strip()}\n" for s in segments)


# ---------------------------------------------------------------------------------------
# faster-whisper wrapper
# ---------------------------------------------------------------------------------------
def default_cpu_threads() -> int:
    return max(1, min(8, os.cpu_count() or 4))


class Transcriber:
    """Loads bundled models from disk (never the network) and caches the last one used."""

    def __init__(self, models_root: Path):
        self.models_root = models_root
        self._lock = threading.Lock()
        self._model = None
        self._model_key: str | None = None

    def model_dir(self, key: str) -> Path:
        return self.models_root / key

    def load(self, key: str):
        get_option(key)  # validates the key
        with self._lock:
            if self._model is not None and self._model_key == key:
                return self._model
            model_dir = self.model_dir(key)
            missing = missing_files(model_dir) if model_dir.is_dir() else ["(folder missing)"]
            if missing:
                raise ModelNotFoundError(
                    f"The '{key}' model is not installed correctly.\n"
                    f"Folder: {model_dir}\nMissing: {', '.join(missing)}\n\n"
                    "Please reinstall MeetingScribe."
                )
            # Free the previous model before loading another (large-v3 alone needs ~2 GB RAM).
            self._model = None
            self._model_key = None

            from faster_whisper import WhisperModel

            log.info("Loading model %s from %s", key, model_dir)
            self._model = WhisperModel(
                str(model_dir),
                device="cpu",
                compute_type="int8",
                cpu_threads=default_cpu_threads(),
                local_files_only=True,
            )
            self._model_key = key
            return self._model

    def transcribe_file(
        self,
        key: str,
        audio_path: Path,
        speaker: str,
        progress: ProgressCallback | None = None,
    ) -> list[Segment]:
        model = self.load(key)
        segments_iter, info = model.transcribe(str(audio_path), **TRANSCRIBE_KWARGS)
        log.info(
            "%s: detected language %s (p=%.2f), duration %.1fs",
            audio_path.name,
            info.language,
            info.language_probability,
            info.duration,
        )
        duration = max(float(info.duration or 0.0), 1e-6)
        result: list[Segment] = []
        for seg in segments_iter:  # generator: decoding happens while iterating
            text = seg.text.strip()
            if text:
                result.append(Segment(float(seg.start), float(seg.end), speaker, text))
            if progress:
                progress(min(1.0, float(seg.end) / duration))
        if progress:
            progress(1.0)
        return result
