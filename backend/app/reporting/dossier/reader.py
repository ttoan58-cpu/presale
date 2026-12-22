"""Read a machine list back from a workbook laid out like the ones this tool writes.

Any sheet with "Tên máy chủ", "vCPU" and "RAM" in one row becomes a work item. Equal machines that
follow each other are folded into one group. Text in the file is data: nothing in it is executed.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from typing import Any

from openpyxl import load_workbook

from app.modules.dossier.v1_0_0.inputs import STORAGES, ZONES

MAX_UNPACKED = 200 * 1024 * 1024
MAX_ROWS = 3000
COLUMNS = {
    "zone": ("vung",),
    "code": ("ma may",),
    "name": ("ten may chu", "ten may"),
    "function": ("chuc nang",),
    "vcpu": ("vcpu",),
    "ram_gb": ("ram",),
    "gpu": ("gpu",),
    "os_gb": ("disk os",),
    "data_gb": ("disk du lieu",),
    "storage": ("loai luu tru",),
    "note": ("ghi chu",),
}
DATABASE = re.compile(r"csdl|co so du lieu|may chu du lieu|database|postgres|mysql|mariadb|mongo|oracle|sql server|timescale")
NOT_DATABASE = re.compile(r"kho du lieu|etl|opensearch|elastic|chi muc")
BACKUP = re.compile(r"sao luu|backup")
K8S = re.compile(r"k8s|kubernetes")


class UnreadableWorkbook(ValueError):
    pass


def plain(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip().casefold()


def whole(value: Any) -> int:
    """A cell typed as text may use Vietnamese separators: 1.024 is one thousand and twenty-four."""
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int | float):
        return max(0, round(value))
    text = str(value).strip()
    if re.fullmatch(r"\d{1,3}([., ]\d{3})+", text):
        text = re.sub(r"[., ]", "", text)
    return round(float(text)) if re.fullmatch(r"\d+(\.\d+)?", text) else 0


def read_workbook(content: bytes) -> dict[str, Any]:
    """Return {"title", "items", "skipped"} ready to be merged into a dossier input."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_UNPACKED:
                raise UnreadableWorkbook("File quá lớn sau khi giải nén.")
        book = load_workbook(io.BytesIO(content), data_only=False, keep_links=False)
    except UnreadableWorkbook:
        raise
    except Exception as exc:
        raise UnreadableWorkbook("Không đọc được file. Hãy chọn file .xlsx và bỏ mật khẩu nếu có.") from exc

    items, skipped, title, names, traffic = [], [], "", {}, []
    for sheet in book.worksheets:
        header = _header(sheet)
        if header is None:
            if plain(sheet.title) == "tong hop":
                title = str(sheet["A1"].value or "")[:200]
                names = {str(r[0]).strip(): str(r[1]).strip()[:160] for r in sheet.iter_rows(min_row=4, max_row=60, max_col=2, values_only=True) if r[0] and r[1]}
            traffic += _traffic(sheet)
            continue
        groups = _groups(sheet, *header, skipped)
        if groups:
            heading = str(sheet["A1"].value or sheet.title)
            name = re.sub(r"\s*:\s*danh mục máy.*$", "", re.split(r"\s+[—–-]\s+", heading, maxsplit=1)[-1], flags=re.I)
            code = re.sub(r"[\[\]:*?/\\']", " ", sheet.title).strip()[:25]
            is_dr = plain(code) in ("dr", "dc2") or bool(re.search(r"\b(dr|dc2)\b", plain(code)))
            items.append({"code": code, "name": names.get(code) or name[:160] or code, "site": "dr" if is_dr else "dc", "groups": groups})
    if not items:
        raise UnreadableWorkbook("Không thấy sheet nào có cột Tên máy chủ, vCPU và RAM.")
    return {"title": title, "items": items, "traffic": traffic[:60], "skipped": skipped}


def _traffic(sheet: Any) -> list[dict[str, Any]]:
    """The busy-hour table: users × Mbps, or requests per second × KB."""
    rows: list[dict[str, Any]] = []
    kind = None
    for values in sheet.iter_rows(max_row=min(sheet.max_row, 200), max_col=10, values_only=True):
        cells = [*values, *[None] * 10][:10]
        head = plain(cells[2])
        if head.startswith(("nguoi dung dong thoi", "nguoi dung hoac yeu cau", "yeu cau/giay")):
            kind = "users" if head.startswith("nguoi") else "requests"
        elif kind:
            if not all(isinstance(c, int | float) and c > 0 for c in cells[2:4]) or not cells[0]:
                break
            # A table holding both kinds says which one a row is in the "Cách tính" column.
            how = plain(cells[5])
            row_kind = "requests" if how.startswith("yeu cau") else "users" if how.startswith("nguoi dung") else kind
            rows.append({"name": str(cells[0])[:120], "kind": row_kind, "basis": str(cells[1] or "")[:200], "quantity": cells[2], "size": cells[3], "note": str(cells[9] or "")[:200]})
    return rows


def _header(sheet: Any) -> tuple[int, dict[str, int]] | None:
    for row in sheet.iter_rows(min_row=1, max_row=min(20, sheet.max_row), max_col=30):
        found: dict[str, int] = {}
        for cell in row:
            text = plain(cell.value)
            for field, names in COLUMNS.items():
                if field not in found and text and any(text.startswith(n) for n in names):
                    found[field] = cell.column
        if {"name", "vcpu", "ram_gb"} <= found.keys():
            return row[0].row, found
    return None


def _groups(sheet: Any, header: int, columns: dict[str, int], skipped: list[str]) -> list[dict[str, Any]]:
    zones = {plain(text): zone for zone, (text, _) in ZONES.items()} | {"quan tri": "mgmt", "luu tru, sao luu": "sto", "web": "dmz", "csdl": "db"}
    storages = {plain(text): key for key, text in STORAGES.items()} | {"object s3": "object", "s3": "object", "object": "object", "ssd": "block_ssd", "hdd": "block_hdd"}
    groups: list[dict[str, Any]] = []
    numbers: list[int | None] = []
    for row in sheet.iter_rows(min_row=header + 1, max_row=min(sheet.max_row, header + MAX_ROWS)):
        cells = {c.column: c for c in row}
        get = {field: cells[col].value if col in cells else None for field, col in columns.items()}
        name = str(get["name"] or "").strip()
        zone = zones.get(plain(get.get("zone")))
        if not name or (not zone and plain(name) in ("cong", "tong", "tong cong")):
            continue
        vcpu, ram, data = whole(get["vcpu"]), whole(get["ram_gb"]), whole(get.get("data_gb"))
        if not zone or (vcpu > 0) != (ram > 0) or (not vcpu and not data):
            if vcpu or ram or data:
                skipped.append(f"{sheet.title}, dòng {row[0].row}: {name[:80]}")
            continue
        name = re.sub(r"\s*\((DC1|DC2|DR)\)$", "", name)
        match = re.fullmatch(r"(.*\S)\s+(\d{1,3})", name)
        base, order = (match[1], int(match[2])) if match else (name, None)
        text = plain(f"{name} {get.get('function') or ''}")
        cell = cells.get(columns.get("data_gb", 0))
        group = {
            "zone": zone,
            "name": base[:160],
            "function": str(get.get("function") or "").strip()[:200],
            "vcpu": vcpu,
            "ram_gb": ram,
            "gpu": str(get.get("gpu") or "").strip()[:80] if vcpu else "",
            "os_gb": whole(get.get("os_gb")),
            "data_gb": data,
            "storage": storages.get(plain(get.get("storage")), "block_ssd"),
            "proposed": bool(cell is not None and cell.fill.fill_type == "solid" and str(cell.fill.fgColor.rgb).endswith("FBE5D6")),
            "database": bool(vcpu and zone == "db" and DATABASE.search(text) and not NOT_DATABASE.search(plain(name))),
            "k8s": bool(vcpu and K8S.search(text)),
            "backup": bool(data and zone == "sto" and BACKUP.search(plain(name))),
            "note": str(get.get("note") or "").strip()[:300],
        }
        last = groups[-1] if groups else None
        if last and order and order == last["count"] + 1 and numbers[-1] and {k: v for k, v in last.items() if k != "count"} == group:
            last["count"] += 1
        else:
            groups.append(group | {"count": 1})
            numbers.append(order if order == 1 else None)
            if order != 1 and order is not None:
                groups[-1]["name"] = name[:160]
    for group, order in zip(groups, numbers, strict=True):
        if group["count"] == 1 and order == 1:
            group["name"] = f"{group['name']} 01"[:160]
    return groups
