"""Эмпирические константы зафиксированы тестом (правило процесса)."""

from pathlib import Path

import yaml


def test_paper_keep_workly_max() -> None:
    rules = yaml.safe_load(Path("config/rules.yaml").read_text(encoding="utf-8"))
    assert rules["paper_keep_workly_max_min"] == 120
