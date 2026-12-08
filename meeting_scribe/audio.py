"""Dual-channel silent capture: default microphone + default WASAPI loopback (PyAudioWPatch).

Each channel runs a PortAudio callback stream; a writer thread drains its queue to a WAV
file. WASAPI loopback delivers *no* callbacks while nothing is playing, so the writer pads
gaps with silence against a shared wall clock. That keeps mic.wav and system.wav on the same
timeline, so segment timestamps from both files can be merged chronologically.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

SAMPLE_WIDTH = 2  # paInt16
MAX_GAP_TOLERANCE_S = 0.25  # pad when a stream falls behind the wall clock by more than this
SILENCE_BLOCK_S = 1.0
PA_CONTINUE = 0  # pyaudio.paContinue; kept as a constant so the real-time callback stays import-free


class RecorderError(RuntimeError):
    """Raised when recording cannot start at all (no usable device)."""


@dataclass
class ChannelResult:
    label: str
    path: Path
    ok: bool
    seconds: float = 0.0
    error: str | None = None


@dataclass
class _Candidate:
    device: dict
    rate: int
    channels: int


@dataclass
class _Channel:
    label: str
    path: Path
    stream: object = None
    rate: int = 0
    channels: int = 0
    device_name: str = ""
    queue: queue.Queue = field(default_factory=queue.Queue)
    writer: threading.Thread | None = None
    wav: wave.Wave_write | None = None
    t0: float = 0.0
    frames_written: int = 0
    error: str | None = None
    started: bool = False

    # --- PortAudio callback (runs on a PortAudio thread: keep it tiny) ---
    def callback(self, in_data, frame_count, time_info, status):  # noqa: ARG002
        self.queue.put((time.monotonic(), in_data, frame_count))
        return (None, PA_CONTINUE)

    def _write_silence(self, frames: int) -> None:
        assert self.wav is not None
        block = int(self.rate * SILENCE_BLOCK_S)
        zero_block = b"\x00" * (block * self.channels * SAMPLE_WIDTH)
        while frames > 0:
            n = min(frames, block)
            self.wav.writeframes(zero_block[: n * self.channels * SAMPLE_WIDTH])
            self.frames_written += n
            frames -= n

    def _writer_loop(self) -> None:
        try:
            while True:
                item = self.queue.get()
                if item is None:
                    break
                arrived, data, frame_count = item
                chunk_start = arrived - frame_count / self.rate
                expected = int(max(0.0, chunk_start - self.t0) * self.rate)
                gap = expected - self.frames_written
                if gap > self.rate * MAX_GAP_TOLERANCE_S:
                    self._write_silence(gap)
                self.wav.writeframes(data)  # type: ignore[union-attr]
                self.frames_written += frame_count
        except Exception as exc:  # noqa: BLE001 - disk full etc.; never kill the app
            log.exception("Writer for %s failed", self.label)
            self.error = f"Could not write {self.path.name}: {exc}"

    def start(self, t0: float) -> None:
        self.t0 = t0
        self.writer = threading.Thread(target=self._writer_loop, name=f"wav-{self.label}", daemon=True)
        self.writer.start()
        self.stream.start_stream()  # type: ignore[attr-defined]
        self.started = True

    def is_alive(self) -> bool:
        try:
            return bool(self.stream is not None and self.stream.is_active())  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return False

    def stop(self, t_end: float) -> ChannelResult:
        if self.stream is not None:
            for action in ("stop_stream", "close"):
                try:
                    getattr(self.stream, action)()
                except Exception as exc:  # noqa: BLE001
                    log.warning("%s.%s failed: %s", self.label, action, exc)
            self.stream = None
        if self.writer is not None:
            self.queue.put(None)
            self.writer.join(timeout=30)
        seconds = 0.0
        if self.wav is not None:
            try:
                # Pad to the full recording length so both files cover the same timeline.
                target = int(max(0.0, t_end - self.t0) * self.rate)
                if self.error is None and target > self.frames_written:
                    self._write_silence(target - self.frames_written)
                seconds = self.frames_written / self.rate if self.rate else 0.0
            except Exception as exc:  # noqa: BLE001
                self.error = self.error or f"Could not finish {self.path.name}: {exc}"
            finally:
                try:
                    self.wav.close()
                except Exception:  # noqa: BLE001
                    pass
                self.wav = None
        ok = self.started and self.error is None and self.path.exists()
        return ChannelResult(self.label, self.path, ok, seconds, self.error)


def _candidates(device: dict | None) -> list[_Candidate]:
    if not device:
        return []
    native_rate = int(device.get("defaultSampleRate") or 48000)
    max_ch = int(device.get("maxInputChannels") or 0)
    if max_ch <= 0:
        return []
    configs = [(native_rate, min(max_ch, 2)), (native_rate, max_ch), (native_rate, 1)]
    configs += [(r, c) for r in (48000, 44100, 16000) for c in (min(max_ch, 2), 1)]
    seen, result = set(), []
    for rate, ch in configs:
        if (rate, ch) not in seen and ch > 0:
            seen.add((rate, ch))
            result.append(_Candidate(device, rate, ch))
    return result


class Recorder:
    """Records mic.wav and system.wav into ``session_dir`` until :meth:`stop` is called."""

    def __init__(self, session_dir: Path):
        self.session_dir = session_dir
        self._pa = None
        self._channels: list[_Channel] = []
        self._t0 = 0.0
        self.warnings: list[str] = []

    # ---- device discovery -------------------------------------------------------------
    def _mic_devices(self) -> list[dict]:
        import pyaudiowpatch as pyaudio

        pa = self._pa
        devices: list[dict] = []
        try:
            wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            idx = wasapi.get("defaultInputDevice", -1)
            if idx is not None and idx >= 0:
                devices.append(pa.get_device_info_by_index(idx))
        except Exception as exc:  # noqa: BLE001
            log.info("No WASAPI default input: %s", exc)
        try:
            devices.append(pa.get_default_input_device_info())  # MME fallback
        except Exception as exc:  # noqa: BLE001
            log.info("No default input device: %s", exc)
        return [d for d in devices if not d.get("isLoopbackDevice")]

    def _loopback_devices(self) -> list[dict]:
        import pyaudiowpatch as pyaudio

        pa = self._pa
        try:
            return [pa.get_default_wasapi_loopback()]
        except Exception as exc:  # noqa: BLE001
            log.info("get_default_wasapi_loopback failed: %s", exc)
        try:
            wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            speakers = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
            if speakers.get("isLoopbackDevice"):
                return [speakers]
            for loopback in pa.get_loopback_device_info_generator():
                if speakers["name"] in loopback["name"]:
                    return [loopback]
        except Exception as exc:  # noqa: BLE001
            log.info("Loopback discovery failed: %s", exc)
        return []

    def _open_channel(self, label: str, filename: str, devices: list[dict]) -> _Channel | None:
        import pyaudiowpatch as pyaudio

        channel = _Channel(label=label, path=self.session_dir / filename)
        last_error: Exception | None = None
        for device in devices:
            for cand in _candidates(device):
                try:
                    channel.rate, channel.channels = cand.rate, cand.channels
                    stream = self._pa.open(
                        format=pyaudio.paInt16,
                        channels=cand.channels,
                        rate=cand.rate,
                        input=True,
                        input_device_index=int(device["index"]),
                        frames_per_buffer=int(cand.rate * 0.05),
                        stream_callback=channel.callback,
                        start=False,
                    )
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    continue
                channel.stream = stream
                channel.device_name = str(device.get("name", "?"))
                wav = wave.open(str(channel.path), "wb")
                wav.setnchannels(cand.channels)
                wav.setsampwidth(SAMPLE_WIDTH)
                wav.setframerate(cand.rate)
                channel.wav = wav
                log.info("%s: %s @ %d Hz x%d", label, channel.device_name, cand.rate, cand.channels)
                return channel
        log.warning("Could not open %s (%s)", label, last_error)
        return None

    # ---- public API ---------------------------------------------------------------------
    def start(self) -> None:
        try:
            import pyaudiowpatch as pyaudio
        except ImportError as exc:
            raise RecorderError("Audio capture is only supported on Windows (PyAudioWPatch missing).") from exc

        self.session_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._pa = pyaudio.PyAudio()
        except Exception as exc:  # noqa: BLE001
            raise RecorderError(f"Windows audio system could not be started: {exc}") from exc

        mic = self._open_channel("mic", "mic.wav", self._mic_devices())
        system = self._open_channel("system", "system.wav", self._loopback_devices())
        if mic is None:
            self.warnings.append("No microphone found - only the other side will be recorded.")
        if system is None:
            self.warnings.append("Computer sound could not be captured - only your microphone will be recorded.")
        self._channels = [c for c in (mic, system) if c is not None]
        if not self._channels:
            self._terminate()
            raise RecorderError(
                "No microphone or speaker device could be opened.\n\n"
                "Check that a microphone/headset is plugged in and that Windows allows "
                "apps to use the microphone (Settings > Privacy > Microphone)."
            )

        self._t0 = time.monotonic()
        for channel in list(self._channels):
            try:
                channel.start(self._t0)
            except Exception as exc:  # noqa: BLE001
                log.exception("Starting %s failed", channel.label)
                channel.error = f"Could not start {channel.label}: {exc}"
        if not any(c.started for c in self._channels):
            self.stop()
            raise RecorderError("The audio devices were found but could not be started.")

    def dead_channels(self) -> list[str]:
        """Labels of channels whose stream stopped unexpectedly (e.g. headset unplugged)."""
        return [c.label for c in self._channels if c.started and not c.is_alive()]

    def elapsed(self) -> float:
        return time.monotonic() - self._t0 if self._t0 else 0.0

    def stop(self) -> dict[str, ChannelResult]:
        t_end = time.monotonic()
        results = {c.label: c.stop(t_end) for c in self._channels}
        self._terminate()
        return results

    def _terminate(self) -> None:
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:  # noqa: BLE001
                pass
            self._pa = None


def probe_devices() -> dict:
    """Small diagnostic used by the self-test: list host APIs and default devices."""
    import pyaudiowpatch as pyaudio

    pa = pyaudio.PyAudio()
    try:
        info = {"host_apis": [pa.get_host_api_info_by_index(i)["name"] for i in range(pa.get_host_api_count())]}
        info["device_count"] = pa.get_device_count()
        return info
    finally:
        pa.terminate()
