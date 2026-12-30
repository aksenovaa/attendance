"""Эмпирическая константа допуска минимальных вставок зафиксирована (вариант B)."""

from pathlib import Path

import yaml


def test_min_insert_tolerance():
    rules = yaml.safe_load(Path("config/rules.yaml").read_text(encoding="utf-8"))
    assert rules["writeback"]["min_insert_tolerance_min"] == 30
