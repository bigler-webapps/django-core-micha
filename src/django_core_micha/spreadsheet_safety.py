"""Literal spreadsheet values for CSV and XLSX exports."""

import re

_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")


def csv_safe_value(value):
    """Neutralize formula-like strings while preserving other value types."""
    if value is None:
        return ""
    if isinstance(value, str) and value and value[0] in "=+-@\t\r":
        if not _NUMBER.fullmatch(value):
            return "'" + value
    return value


def write_safe_xlsx_cell(cell, value):
    """Write strings as literal text and preserve other supported cell types."""
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"
