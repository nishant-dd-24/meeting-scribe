from meeting_scribe.transcriber import (
    TRANSCRIBE_KWARGS,
    Segment,
    drop_echo_duplicates,
    format_timestamp,
    format_transcript,
    merge_segments,
)


def test_format_timestamp():
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(59.9) == "00:59"
    assert format_timestamp(61) == "01:01"
    assert format_timestamp(75 * 60 + 3) == "75:03"
    assert format_timestamp(-4) == "00:00"


def test_merge_is_chronological_across_channels():
    me = [Segment(0.5, 2, "Me", "Hello"), Segment(10, 12, "Me", "Sounds good")]
    other = [Segment(3, 5, "Other", "Hi, can you hear me?"), Segment(13, 14, "Other", " ")]
    merged = merge_segments(me, other)
    assert [s.text for s in merged] == ["Hello", "Hi, can you hear me?", "Sounds good"]


def test_format_transcript_lines():
    text = format_transcript([Segment(65, 70, "Other", "  Budget is approved. ")])
    assert text == "[01:05] [Other] Budget is approved.\n"
    assert "No speech" in format_transcript([])


def test_echo_duplicates_removed_but_real_speech_kept():
    segs = merge_segments(
        [Segment(5.3, 8, "Me", "We will ship the order by Friday."), Segment(20, 22, "Me", "Okay.")],
        [Segment(5.0, 8, "Other", "We will ship the order by Friday"), Segment(20.2, 21, "Other", "Okay")],
    )
    result = drop_echo_duplicates(segs)
    assert [(s.speaker, s.text) for s in result] == [
        ("Other", "We will ship the order by Friday"),
        ("Me", "Okay."),
        ("Other", "Okay"),
    ]


def test_echo_needs_time_overlap():
    segs = [Segment(100, 104, "Me", "We will ship the order by Friday."), Segment(5, 8, "Other", "We will ship the order by Friday")]
    assert len(drop_echo_duplicates(segs)) == 2


def test_whisper_settings_are_translate_with_vad():
    assert TRANSCRIBE_KWARGS["task"] == "translate"
    assert TRANSCRIBE_KWARGS["vad_filter"] is True
