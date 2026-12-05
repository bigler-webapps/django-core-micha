import builtins
import importlib.util
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

import pytest

from django_core_micha.spreadsheet_safety import csv_safe_value, write_safe_xlsx_cell


@pytest.mark.parametrize("value", ["=SUM(A1)", "+cmd", "-cmd", "@cmd", "\tcmd", "\rcmd"])
def test_spreadsheet_safe_csv_triggers(value):
    assert csv_safe_value(value) == "'" + value


@pytest.mark.parametrize("value", ["-5", "+3.2", ".5", "ordinary", "", 5, -3.2, Decimal("-5.2"), True, date(2026, 1, 2), datetime(2026, 1, 2, 3, 4)])
def test_spreadsheet_safe_csv_preserves_values(value):
    assert csv_safe_value(value) == value
    assert type(csv_safe_value(value)) is type(value)


def test_spreadsheet_safe_csv_none():
    assert csv_safe_value(None) == ""


def test_spreadsheet_safe_xlsx_round_trip():
    openpyxl = pytest.importorskip("openpyxl")
    Workbook, load_workbook = openpyxl.Workbook, openpyxl.load_workbook
    workbook = Workbook()
    sheet = workbook.active
    formula = '=HYPERLINK("https://example.com", "open")'
    values = [formula, 42, date(2026, 1, 2), None, Decimal("2.5"), True]
    for index, value in enumerate(values, 1):
        write_safe_xlsx_cell(sheet.cell(index, 1), value)
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    result = load_workbook(stream).active
    assert result.cell(1, 1).value == formula
    assert result.cell(1, 1).data_type == "s"
    assert result.cell(2, 1).value == 42
    assert result.cell(2, 1).data_type == "n"
    assert result.cell(3, 1).value == datetime(2026, 1, 2)
    assert result.cell(3, 1).is_date
    assert result.cell(4, 1).value is None
    assert result.cell(5, 1).value == 2.5
    assert result.cell(6, 1).value is True


def test_spreadsheet_safe_import_without_openpyxl():
    import django_core_micha.spreadsheet_safety as module

    real_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "openpyxl" or name.startswith("openpyxl."):
            raise ImportError("openpyxl blocked")
        return real_import(name, *args, **kwargs)

    spec = importlib.util.spec_from_file_location("spreadsheet_safety_isolated", module.__file__)
    isolated = importlib.util.module_from_spec(spec)
    with patch("builtins.__import__", side_effect=blocked_import):
        spec.loader.exec_module(isolated)
    assert isolated.csv_safe_value("=1") == "'=1"
