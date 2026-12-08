"""Catalog of the bundled Whisper models, with the plain-English hardware guidance shown in the UI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# Files a CTranslate2 Whisper model directory must contain to load offline.
REQUIRED_MODEL_FILES = ("model.bin", "config.json", "tokenizer.json")
VOCABULARY_FILES = ("vocabulary.json", "vocabulary.txt")


@dataclass(frozen=True)
class ModelOption:
    key: str  # folder name under models/
    label: str
    warning: str
    approx_size: str


MODEL_OPTIONS: tuple[ModelOption, ...] = (
    ModelOption(
        key="small",
        label="Small (Recommended - Default)",
        warning="Fast on any standard laptop (4 GB+ RAM). Good accuracy.",
        approx_size="~250 MB",
    ),
    ModelOption(
        key="medium",
        label="Medium (Better Accuracy - Slower)",
        warning=(
            "Better for heavy Hindi/Gujarati accents. Needs 8 GB+ RAM; "
            "takes longer after the call."
        ),
        approx_size="~780 MB",
    ),
    ModelOption(
        key="large-v3",
        label="Large-v3 (Best Accuracy - Heavy)",
        warning=(
            "Warning: Very slow on standard laptops without a strong CPU/16 GB+ RAM. "
            "May take several minutes per recording."
        ),
        approx_size="~1.6 GB",
    ),
)

DEFAULT_MODEL = "small"


def get_option(key: str) -> ModelOption:
    for option in MODEL_OPTIONS:
        if option.key == key:
            return option
    raise KeyError(key)


def missing_files(model_dir: Path) -> list[str]:
    """Return the required files missing from ``model_dir`` (empty list means it is usable)."""
    missing = [name for name in REQUIRED_MODEL_FILES if not (model_dir / name).is_file()]
    if not any((model_dir / name).is_file() for name in VOCABULARY_FILES):
        missing.append("vocabulary.json|vocabulary.txt")
    return missing


def is_installed(models_root: Path, key: str) -> bool:
    model_dir = models_root / key
    return model_dir.is_dir() and not missing_files(model_dir)
