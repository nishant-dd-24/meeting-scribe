from datetime import datetime

from meeting_scribe.models import DEFAULT_MODEL, MODEL_OPTIONS, is_installed, missing_files
from meeting_scribe.output import session_dir_for, write_text
from meeting_scribe.prompt import build_prompt, format_duration


def test_prompt_has_required_sections_and_translation_note():
    prompt = build_prompt("[00:01] [Me] Hello", datetime(2026, 1, 2, 15, 4), 3725)
    for section in ("## TL;DR", "## Key Discussion Points", "## Decisions Made", "## Action Items"):
        assert section in prompt
    assert "auto-translated" in prompt and "Hindi, Gujarati and English" in prompt
    assert "[00:01] [Me] Hello" in prompt
    assert "1 h 02 min" in prompt


def test_prompt_empty_transcript():
    assert "No speech was detected" in build_prompt("  ", datetime(2026, 1, 1), 5)


def test_format_duration():
    assert format_duration(42) == "42 s"
    assert format_duration(125) == "2 min 05 s"


def test_session_dir_unique(tmp_path):
    started = datetime(2026, 3, 4, 5, 6, 7)
    first = session_dir_for(started, tmp_path)
    assert first.name == "2026-03-04_05-06-07"
    first.mkdir()
    assert session_dir_for(started, tmp_path).name == "2026-03-04_05-06-07_2"


def test_write_text_bom_and_crlf(tmp_path):
    path = tmp_path / "a" / "x.txt"
    write_text(path, "line1\nline2\n")
    assert path.read_bytes() == b"\xef\xbb\xbfline1\r\nline2\r\n"


def test_model_catalog():
    assert [m.key for m in MODEL_OPTIONS] == ["small", "medium", "large-v3"]
    assert DEFAULT_MODEL == "small"
    assert "16 GB" in MODEL_OPTIONS[2].warning and "8 GB" in MODEL_OPTIONS[1].warning


def test_model_file_validation(tmp_path):
    model = tmp_path / "small"
    model.mkdir()
    assert "model.bin" in missing_files(model)
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
        (model / name).write_text("x")
    assert missing_files(model) == []
    assert is_installed(tmp_path, "small") and not is_installed(tmp_path, "medium")
