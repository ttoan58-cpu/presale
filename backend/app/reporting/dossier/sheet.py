"""Thin layer over XlsxWriter: the house style of the sizing sheets, and formulas that carry their result.

Formulas are written with the value the engine already computed, so the numbers show in viewers that
do not calculate. Text typed by users is always written as a string and can never become a formula.
"""

from __future__ import annotations

import math
from typing import Any

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name

GREEN, DARK, LINE, TOTAL, PROPOSED = "#70AD47", "#375623", "#BFBFBF", "#E2EFDA", "#FBE5D6"
ZONE_FILL = {"dmz": "#FDECEC", "app": "#E8F0FC", "db": "#EAF5E3", "sto": "#F4EFE3", "ai": "#FFF4DC", "mgmt": "#F3EAF8"}

STYLES: dict[str, dict[str, Any]] = {
    "title": {"bold": True, "font_size": 14, "font_color": DARK},
    "note": {"font_size": 9, "font_color": "#595959"},
    "heading": {"bold": True, "font_size": 11, "font_color": DARK},
    "header": {"bold": True, "font_color": "#FFFFFF", "bg_color": GREEN, "border": 1, "align": "center", "text_wrap": True},
    "section": {"bold": True, "bg_color": "#C6E0B4", "border": 1},
    "text": {"border": 1, "text_wrap": True, "align": "left", "indent": 1},
    "center": {"border": 1, "align": "center"},
    "number": {"border": 1, "num_format": "#,##0"},
    "decimal": {"border": 1, "num_format": "#,##0.0##"},
    "percent": {"border": 1, "num_format": "0.0#%"},
    "total": {"bold": True, "bg_color": TOTAL, "border": 1, "text_wrap": True},
    "total_number": {"bold": True, "bg_color": TOTAL, "border": 1, "num_format": "#,##0"},
    "total_decimal": {"bold": True, "bg_color": TOTAL, "border": 1, "num_format": "#,##0.0##"},
    "plain": {"text_wrap": True},
}


class Book:
    def __init__(self, stream: Any, title: str) -> None:
        self.book = xlsxwriter.Workbook(stream, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
        self.book.set_properties({"title": title, "comments": "Tạo bởi Presales Sizing"})
        self._formats: dict[tuple[str, str | None], Any] = {}

    def style(self, name: str, fill: str | None = None) -> Any:
        key = (name, fill)
        if key not in self._formats:
            look = {"font_name": "Arial", "font_size": 10, "valign": "vcenter", "border_color": LINE, **STYLES[name]}
            self._formats[key] = self.book.add_format(look | ({"bg_color": fill} if fill else {}))
        return self._formats[key]

    def sheet(self, name: str, widths: list[float], hidden: bool = False, landscape: bool = True) -> Sheet:
        sheet = self.book.add_worksheet(name)
        if hidden:
            sheet.hide()
        if landscape:
            sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.hide_gridlines(2)
        for index, width in enumerate(widths):
            sheet.set_column(index, index, width)
        return Sheet(self, sheet, name, widths)

    def close(self) -> None:
        self.book.close()


class Sheet:
    """Cells are addressed as in Excel: rows from 1, columns by position from 0."""

    def __init__(self, book: Book, sheet: Any, name: str, widths: list[float]) -> None:
        self.book, self.raw, self.name, self.widths = book, sheet, name, widths

    @property
    def quoted(self) -> str:
        return "'" + self.name.replace("'", "''") + "'"

    def put(self, row: int, col: int, value: Any, style: str = "text", fill: str | None = None) -> None:
        look = self.book.style(style, fill)
        if value is None or value == "":
            self.raw.write_blank(row - 1, col, None, look)
        elif isinstance(value, bool | str):
            self.raw.write_string(row - 1, col, str(value), look)
        else:
            self.raw.write_number(row - 1, col, value, look)

    def calc(self, row: int, col: int, formula: str, value: Any, style: str = "number", fill: str | None = None) -> None:
        self.raw.write_formula(row - 1, col, formula, self.book.style(style, fill), value)

    def merge(self, row: int, first: int, last: int, value: str, style: str = "text", fill: str | None = None) -> None:
        if first == last:
            self.put(row, first, value, style, fill)
        else:
            self.raw.merge_range(row - 1, first, row - 1, last, "", self.book.style(style, fill))
            self.put(row, first, value, style, fill)

    def title(self, text: str, note: str = "") -> None:
        self.raw.set_row(0, 24)
        self.put(1, 0, text, "title")
        if note:
            self.put(2, 0, note, "note")

    def header(self, row: int, names: list[str], height: float = 30) -> None:
        """An empty name joins the column to the one before it."""
        self.raw.set_row(row - 1, height)
        col = 0
        while col < len(names):
            last = col
            while last + 1 < len(names) and not names[last + 1]:
                last += 1
            self.merge(row, col, last, names[col], "header")
            col = last + 1

    def fit(self, row: int, cells: list[tuple[str, float]], least: float = 16) -> None:
        """Set the height a wrapped row needs, because Excel does not grow merged cells."""
        lines = max((sum(math.ceil(max(1, len(part)) * 1.12 / max(1, width)) for part in str(text).split("\n")) for text, width in cells if text), default=1)
        self.raw.set_row(row - 1, max(least, 13.5 * lines + 3))

    def one_page(self) -> None:
        self.raw.fit_to_pages(1, 1)

    def picture(self, row: int, col: int, content: bytes, pixels: tuple[float, float], wide: float, text: str) -> None:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(content)) as image:
            scale = wide / image.width
        self.raw.insert_image(row - 1, col, "so-do.png", {"image_data": io.BytesIO(content), "x_scale": scale, "y_scale": scale, "object_position": 3, "description": text})


def col(index: int) -> str:
    return xl_col_to_name(index)
