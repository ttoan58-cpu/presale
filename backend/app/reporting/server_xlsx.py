"""Excel export of one server sizing calculation."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.core.engine import Outcome
from app.modules.server.virtualization_v1_0_0 import DEFAULTS

HEADER = PatternFill("solid", fgColor="17324D")
ASSUMED = PatternFill("solid", fgColor="FFF3CD")
STATUS = {"pass": "Đạt", "fail": "Không đạt", "warn": "Cần xem lại", "not_evaluated": "Chưa đánh giá"}
LIMIT = {"cpu": "CPU", "ram": "RAM", "both": "CPU và RAM như nhau"}

RESULTS = [
    ("total_vms", "Máy ảo cuối kỳ", "máy ảo"),
    ("total_vcpu", "Tổng vCPU", "vCPU"),
    ("required_cores", "Core vật lý cần", "core"),
    ("required_ram_gb", "RAM cần", "GB"),
    ("hosts_by_cpu", "Số server theo CPU", "server"),
    ("hosts_by_ram", "Số server theo RAM", "server"),
    ("limiting_resource", "Tài nguyên thiếu trước", ""),
    ("minimum_hosts", "Số server tối thiểu", "server"),
    ("recommended_hosts", "Số server đề xuất", "server"),
    ("hosts", "Số server của phương án", "server"),
    ("cores_per_host", "Core mỗi server", "core"),
    ("ram_gb_per_host", "RAM mỗi server", "GB"),
    ("cpu_load_normal_pct", "Tải CPU bình thường", "%"),
    ("cpu_load_failed_pct", "Tải CPU khi hỏng server", "%"),
    ("ram_load_normal_pct", "Tải RAM bình thường", "%"),
    ("ram_load_failed_pct", "Tải RAM khi hỏng server", "%"),
    ("vcpu_per_core_failed", "vCPU trên core khi hỏng server", "vCPU/core"),
    ("network_ports", "Tổng cổng mạng server", "cổng"),
]

INPUTS = [
    ("growth_pct_per_year", "Tăng trưởng mỗi năm", "%"),
    ("sockets", "Số socket mỗi server", "socket"),
    ("cores_per_socket", "Core mỗi socket", "core"),
    ("dimms_per_socket", "Số DIMM mỗi socket", "DIMM"),
    ("dimm_gb", "Dung lượng mỗi DIMM", "GB"),
    ("memory_channels_per_socket", "Kênh RAM mỗi socket", "kênh"),
    ("dimm_slots_per_socket", "Khe RAM mỗi socket", "khe"),
    *[(field, row[2], row[1]) for field, row in DEFAULTS.items()],
    ("chosen_hosts", "Số server tự chọn", "server"),
    ("nic_ports", "Cổng mạng mỗi server", "cổng"),
    ("nic_speed_gbps", "Tốc độ mỗi cổng", "Gbps"),
    ("peak_network_gbps", "Lưu lượng giờ cao điểm của cụm", "Gbps"),
]


def _rows(sheet: Worksheet, rows: list[list], widths: list[int], header: bool = True) -> None:
    for line, row in enumerate(rows, 1):
        for column, value in enumerate(row, 1):
            cell = sheet.cell(line, column, value)
            if isinstance(value, str):
                # User text that starts with "=" must stay text, never become a formula.
                cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    if header:
        for cell in sheet[1]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEADER
        sheet.freeze_panes = "A2"
    for column, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True


def build_workbook(outcome: Outcome, project: str, customer: str, scenario: str, revision: int, created_at: datetime, author: str) -> bytes:
    book = Workbook()
    summary = book.active
    summary.title = "Tóm tắt"
    local = created_at.astimezone(ZoneInfo("Asia/Ho_Chi_Minh"))
    rows: list[list] = [
        ["Sizing cụm server ảo hoá", None, None],
        ["Dự án", project, None],
        ["Khách hàng", customer, None],
        ["Phương án", f"{scenario}, lần tính {revision}", None],
        ["Người tính", author, None],
        ["Thời điểm tính", local.strftime("%d/%m/%Y %H:%M"), "Giờ Việt Nam"],
        ["Công thức", f"{outcome.formula_id} {outcome.formula_version}", None],
        [None, None, None],
        ["Kết quả", "Giá trị", "Đơn vị"],
    ]
    if outcome.results:
        for key, label, unit in RESULTS:
            value = outcome.results.get(key)
            if value is not None:
                rows.append([label, LIMIT[value] if key == "limiting_resource" else value, unit])
    else:
        rows.append(["Không có kết quả vì còn lỗi chặn", None, None])
    findings_at = len(rows) + 2
    rows += [[None, None, None], ["Lỗi và cảnh báo", None, None]]
    rows += [["Lỗi chặn" if f.severity == "error" else "Cảnh báo", f.message, None] for f in [*outcome.errors, *outcome.warnings]] or [["Không có", None, None]]
    _rows(summary, rows, [36, 70, 16], header=False)
    summary["A1"].font = Font(bold=True, size=14)
    for line in (9, findings_at):
        for cell in summary[line]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEADER

    data = outcome.normalized_input
    assumed = {a.field for a in outcome.assumptions}

    workloads = [["Nhóm máy ảo", "Số máy ảo hiện tại", "vCPU mỗi máy", "RAM mỗi máy (GB)", "vCPU trên core", "Nguồn tỷ lệ"]]
    for index, group in enumerate(data["workloads"]):
        source = "Giả định" if f"workloads.{index}.vcpu_per_core" in assumed else "Người dùng nhập"
        workloads.append([group["name"], group["vm_count"], group["vcpu_per_vm"], group["ram_gb_per_vm"], group["vcpu_per_core"], source])
    _rows(book.create_sheet("Nhu cầu máy ảo"), workloads, [34, 20, 16, 18, 16, 20])

    inputs = [["Thông số", "Giá trị", "Đơn vị", "Nguồn"]]
    for field, label, unit in INPUTS:
        value = data.get(field)
        inputs.append([label, "Chưa nhập" if value is None else value, unit, "" if value is None else "Giả định" if field in assumed else "Người dùng nhập"])
    sheet = book.create_sheet("Thông số")
    _rows(sheet, inputs, [42, 16, 14, 20])
    for row in sheet.iter_rows(min_row=2):
        if row[3].value == "Giả định":
            for cell in row:
                cell.fill = ASSUMED

    _rows(
        book.create_sheet("Giả định"),
        [["Giả định", "Giá trị", "Đơn vị", "Lý do", "Nguồn"]] + [[a.label, a.value, a.unit, a.rationale, a.source or "Chưa có"] for a in outcome.assumptions],
        [42, 12, 14, 60, 60],
    )
    _rows(book.create_sheet("Kiểm tra"), [["Hạng mục", "Kết quả", "Chi tiết"]] + [[c.label, STATUS[c.status], c.detail] for c in outcome.checks], [42, 18, 80])
    _rows(
        book.create_sheet("Diễn giải"),
        [["Bước", "Cách tính", "Thay số", "Kết quả", "Đơn vị"]] + [[t.label, t.expression, t.substitution, t.value, t.unit] for t in outcome.trace],
        [42, 50, 42, 14, 14],
    )
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
