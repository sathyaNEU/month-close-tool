"""The child process that reads a workbook for :mod:`close_app.journals.xlsx`: the first sheet as CSV on stdout, or
``{"error": ...}`` on stderr and exit code 3.

It imports the standard library and ``openpyxl`` only, and keeps numpy out. With the app's modules (FastAPI,
pydantic, SQLAlchemy) and numpy, which openpyxl imports when it can and whose OpenBLAS starts a thread per CPU and
reserves address space for each, the child peaked at 247 MiB of its 256 MiB address-space limit on a two-row
workbook, and on a GitHub runner it ran out (``SystemError: error return without exception set``). Without them
it peaks at about 45 MiB, so the limit is left for the workbook. Tests keep it that way.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from datetime import date, datetime
from decimal import Decimal


def text(value: object) -> str:
    """A cell's cached value as the text a CSV import reads."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(Decimal(str(value)))
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def convert(data: bytes) -> bytes:  # pragma: no cover - runs in the child process; tested through xlsx.to_csv
    from openpyxl import load_workbook

    formulas = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    values = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheet_f, sheet_v = formulas.worksheets[0], values.worksheets[0]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for r, (row_f, row_v) in enumerate(zip(sheet_f.iter_rows(), sheet_v.iter_rows(), strict=False), start=1):
        cells = []
        for cell_f, cell_v in zip(row_f, row_v, strict=False):
            if isinstance(cell_f.value, str) and cell_f.value.startswith("=") and cell_v.value is None:
                raise ValueError(f"row {r}: a formula has no calculated value; open and save the workbook in Excel")
            cells.append(text(cell_v.value))
        while cells and cells[-1] == "":
            cells.pop()
        if cells:
            writer.writerow(cells)
    return out.getvalue().encode("utf-8")


def main() -> int:  # pragma: no cover - the subprocess entry point
    sys.modules["numpy"] = None  # type: ignore[assignment]  # openpyxl then does without it (see the module notes)
    try:
        sys.stdout.buffer.write(convert(sys.stdin.buffer.read()))
    except Exception as exc:
        sys.stderr.write(json.dumps({"error": f"{type(exc).__name__}: {exc}"[:500]}) + "\n")
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
