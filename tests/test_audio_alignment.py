"""The writer pads silence so loopback (which goes quiet when nothing plays) stays time-aligned."""

import queue
import wave

from meeting_scribe.audio import _Channel


def test_gap_is_padded_and_tail_filled(tmp_path):
    path = tmp_path / "system.wav"
    wav = wave.open(str(path), "wb")
    wav.setnchannels(1)
    wav.setsampwidth(2)
    wav.setframerate(1000)
    ch = _Channel(label="system", path=path, rate=1000, channels=1, wav=wav, queue=queue.Queue())
    ch.t0 = 100.0
    ch.started = True
    # first 0.1 s arrives on time; then nothing until a chunk that *ends* at t=103.1
    ch.queue.put((100.1, b"\x01\x00" * 100, 100))
    ch.queue.put((103.1, b"\x01\x00" * 100, 100))
    ch.queue.put(None)
    ch._writer_loop()
    assert ch.frames_written == 3100  # 100 + 2900 silence + 100
    result = ch.stop(t_end=105.0)
    assert result.ok
    assert abs(result.seconds - 5.0) < 1e-6
    with wave.open(str(path), "rb") as wf:
        assert wf.getnframes() == 5000
