"""Document parsing (TL-PL-05 pdf.extract, TL-PL-06 xlsx.parse). Content is untrusted data."""
from __future__ import annotations

import io

from app.core.errors import ToolError


def pdf_text(data: bytes) -> list[str]:
    """Returns text per page. Raises NO_TEXT_LAYER for scanned PDFs (OCR is out of scope; human queue)."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except (PdfReadError, ValueError, KeyError) as exc:
        raise ToolError(f"PDF could not be parsed: {exc}", code="PARSE_FAILED", status=422) from exc
    if not any(p.strip() for p in pages):
        raise ToolError("PDF has no text layer", code="NO_TEXT_LAYER", status=422)
    return pages


def xlsx_cells(data: bytes, max_rows: int = 200, max_cols: int = 30) -> list[tuple[str, str]]:
    """Returns [(locator 'Sheet!B7', text)] for non-empty cells (computed values, not formulas)."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
        raise ToolError(f"Excel could not be parsed: {exc}", code="PARSE_FAILED", status=422) from exc
    out: list[tuple[str, str]] = []
    for ws in wb.worksheets:
        for r_idx, row in enumerate(ws.iter_rows(max_row=max_rows, max_col=max_cols, values_only=True), start=1):
            for c_idx, v in enumerate(row, start=1):
                if v is not None and str(v).strip():
                    out.append((f"{ws.title}!{get_column_letter(c_idx)}{r_idx}", str(v).strip()))
    wb.close()
    return out
