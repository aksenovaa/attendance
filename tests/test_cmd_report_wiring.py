"""Wiring cmd_report: preset last сдвигает месяц; пустой фильтр -> SystemExit."""

import argparse
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from attendance import cli


def _ns(tmp_path, **kw):
    (tmp_path / "last_run.txt").write_text("run", encoding="utf-8")
    base = {
        "month": "2026-12",
        "format": ["csv"],
        "employees": None,
        "from_date": None,
        "to_date": None,
        "preset": None,
        "shop": None,
        "exclude_zero": False,
    }
    base.update(kw)
    return argparse.Namespace(**base)


def _patch(tmp_path, monkeypatch, seen):
    monkeypatch.setattr(
        cli,
        "load_settings",
        lambda: SimpleNamespace(
            out_dir=tmp_path, data_dir=tmp_path, db_path=tmp_path / "t.sqlite"
        ),
    )
    monkeypatch.setattr(cli, "connect", lambda p: MagicMock())
    monkeypatch.setattr(
        cli, "build_final", lambda con, month, run_id: seen.append(month) or []
    )


def test_preset_last_shifts_month(tmp_path, monkeypatch):
    seen = []
    _patch(tmp_path, monkeypatch, seen)
    with pytest.raises(SystemExit):
        cli.cmd_report(_ns(tmp_path, preset="last"))
    assert seen == ["2026-11"]


def test_no_preset_keeps_month(tmp_path, monkeypatch):
    seen = []
    _patch(tmp_path, monkeypatch, seen)
    with pytest.raises(SystemExit):
        cli.cmd_report(_ns(tmp_path))
    assert seen == ["2026-12"]
