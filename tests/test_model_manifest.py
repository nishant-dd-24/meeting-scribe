"""Offline test of the Inno Setup manifest generator (fake Hugging Face API)."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import gen_model_manifest as gen  # noqa: E402

SMALL_FILES = {"config.json": b'{"lang_ids": []}', "tokenizer.json": b"{}", "vocabulary.json": b"[]"}


def fake_fetch(model_sizes):
    def fetch(url: str) -> bytes:
        if "/api/models/" in url:
            sub = url.rsplit("/", 1)[-1]
            key = next(k for k, (s, _, _) in gen.MODELS.items() if s == sub)
            tree = [{"type": "file", "path": f"{sub}/{n}", "size": len(d)} for n, d in SMALL_FILES.items()]
            size = model_sizes[key]
            tree.append({"type": "file", "path": f"{sub}/model.bin", "size": size,
                         "lfs": {"oid": "ab" * 32, "size": size}})
            return json.dumps(tree).encode()
        return SMALL_FILES[url.rsplit("/", 1)[-1]]

    return fetch


GOOD = {"small": 254_000_000, "medium": 785_000_000, "large-v3": 1_556_000_000}


def test_manifest_lists_every_file_with_hashes():
    files = gen.collect("org/repo", "abc123", fetch=fake_fetch(GOOD))
    assert len(files) == 12
    assert {f.key for f in files} == {"small", "medium", "large-v3"}
    cfg = next(f for f in files if f.key == "small" and f.name == "config.json")
    assert cfg.sha256 == hashlib.sha256(SMALL_FILES["config.json"]).hexdigest()
    assert cfg.rel_path == "faster-whisper-small-int8/config.json"

    defines, code = gen.render(files, "org/repo", "abc123")
    assert '#define ModelBaseUrl "https://huggingface.co/org/repo/resolve/abc123/"' in defines
    assert f"#define ModelsTotalBytes {sum(f.size for f in files)}" in defines
    assert "#define ModelFileCount 12" in defines
    assert code.count("AddModelFile(") == 12
    assert "AddModelFile('large-v3', 'model.bin', 'faster-whisper-large-v3-int8/model.bin', '" + "ab" * 32 in code


def test_float16_sized_model_is_rejected():
    with pytest.raises(SystemExit, match="INT8"):
        gen.collect("org/repo", "abc123", fetch=fake_fetch({**GOOD, "small": 484_000_000}))
