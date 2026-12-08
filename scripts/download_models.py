"""Download and verify the three INT8 CTranslate2 Whisper models into models/<key>/.

Used by CI (and for local Windows development). Exits non-zero if any model is missing,
the wrong size (e.g. a float16 model by mistake) or lacks a required file.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

DEFAULT_REPO = "mukowaty/faster-whisper-int8"
DEFAULT_REVISION = "db1cdb5990df067cf53670d86241330c7ea454cf"

# key -> (sub-folder in the repo, min MB, max MB) for model.bin. The ranges only fit INT8
# weights (float16 would be about twice as large), so a wrong model fails loudly.
MODELS = {
    "small": ("faster-whisper-small-int8", 200, 350),
    "medium": ("faster-whisper-medium-int8", 650, 1000),
    "large-v3": ("faster-whisper-large-v3-int8", 1400, 1800),
}
REQUIRED = ("model.bin", "config.json", "tokenizer.json")
VOCAB = ("vocabulary.json", "vocabulary.txt")
CONFIG_KEYS = ("lang_ids", "suppress_ids", "suppress_ids_begin")
MAX_TOTAL_GB = 3.0


def verify(model_dir: Path, min_mb: int, max_mb: int) -> list[str]:
    problems = [f"missing {name}" for name in REQUIRED if not (model_dir / name).is_file()]
    if not any((model_dir / v).is_file() for v in VOCAB):
        problems.append("missing vocabulary.json/vocabulary.txt")
    model_bin = model_dir / "model.bin"
    if model_bin.is_file():
        mb = model_bin.stat().st_size / 1e6
        if not (min_mb <= mb <= max_mb):
            problems.append(f"model.bin is {mb:.0f} MB, expected {min_mb}-{max_mb} MB (INT8)")
    config = model_dir / "config.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            problems += [f"config.json lacks {k}" for k in CONFIG_KEYS if k not in data]
        except ValueError as exc:
            problems.append(f"config.json unreadable: {exc}")
    return problems


def download(repo: str, revision: str, key: str, subfolder: str, dest_root: Path) -> None:
    from huggingface_hub import snapshot_download

    staging = dest_root / ".download"
    shutil.rmtree(staging, ignore_errors=True)
    snapshot_download(
        repo_id=repo,
        revision=revision,
        allow_patterns=[f"{subfolder}/*"],
        local_dir=str(staging),
    )
    src = staging / subfolder
    if not src.is_dir():
        raise RuntimeError(f"{repo}@{revision} has no folder {subfolder}")
    target = dest_root / key
    shutil.rmtree(target, ignore_errors=True)
    shutil.move(str(src), str(target))
    shutil.rmtree(staging, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--revision", default=DEFAULT_REVISION)
    parser.add_argument("--dest", default="models")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    dest_root = Path(args.dest).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    failed = False
    total = 0
    for key, (subfolder, min_mb, max_mb) in MODELS.items():
        target = dest_root / key
        problems = verify(target, min_mb, max_mb) if target.is_dir() else ["not downloaded"]
        if problems and not args.verify_only:
            print(f"[{key}] downloading {args.repo}/{subfolder} @ {args.revision[:10]} ...", flush=True)
            download(args.repo, args.revision, key, subfolder, dest_root)
            problems = verify(target, min_mb, max_mb)
        if problems:
            failed = True
            print(f"[{key}] FAILED: {'; '.join(problems)}", flush=True)
            continue
        size = sum(p.stat().st_size for p in target.iterdir() if p.is_file())
        total += size
        files = ", ".join(sorted(p.name for p in target.iterdir()))
        print(f"[{key}] OK {size / 1e6:.0f} MB: {files}", flush=True)

    print(f"Total model size: {total / 1e9:.2f} GB", flush=True)
    if total / 1e9 > MAX_TOTAL_GB:
        print(f"FAILED: models exceed {MAX_TOTAL_GB} GB budget", flush=True)
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
