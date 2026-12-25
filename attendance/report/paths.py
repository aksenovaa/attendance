"""Единая точка формирования путей отчётов (CLI/UI/check-format/freeze)."""

from __future__ import annotations

from pathlib import Path


def report_path(out_dir: Path | str, month: str, stem: str, fmt: str) -> Path:
    return Path(out_dir) / f"{month}.{stem}.{fmt}"
