"""Guard roster-apply: пустой маппинг и пустой shop у активных строк запрещены."""

import argparse

import pytest

from attendance.cli import cmd_roster_apply


def test_guard_empty_mapping(tmp_path):
    f = tmp_path / "r.csv"
    f.write_text("employee_id;shop;exclude\n", encoding="utf-8-sig")
    with pytest.raises(SystemExit):
        cmd_roster_apply(argparse.Namespace(file=str(f), allow_empty_shop=False))


def test_guard_empty_shop_active(tmp_path):
    f = tmp_path / "r.csv"
    f.write_text("employee_id;shop;exclude\n1;;0\n", encoding="utf-8-sig")
    with pytest.raises(SystemExit):
        cmd_roster_apply(argparse.Namespace(file=str(f), allow_empty_shop=False))
