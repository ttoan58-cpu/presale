"""Write a dossier as the two workbooks a presales engineer hands over: cloud and on-premises."""

from __future__ import annotations

import io
import math
from typing import Any

from app.core.engine import Outcome
from app.modules.dossier.v1_0_0 import show
from app.modules.dossier.v1_0_0.cloud import FIREWALL_SOURCE, FIREWALLS
from app.modules.dossier.v1_0_0.inputs import DEFAULTS, STORAGES, ZONES
from app.modules.dossier.v1_0_0.onprem import HYPERVISOR_CORES, HYPERVISOR_RAM_GB
from app.reporting.dossier.diagrams import hardware_scene, item_scene, zones_scene
from app.reporting.dossier.scene import Scene, png
from app.reporting.dossier.sheet import PROPOSED, ZONE_FILL, Book, Sheet, col

TOTAL_KEYS = ("machines", "vcpu", "ram_gb", "gpu", "ssd_gb", "hdd_gb", "s3_gb")
SECTIONS = (("A. MÁY CHỦ ỨNG DỤNG, CƠ SỞ DỮ LIỆU", ("dmz", "app", "db", "ai")), ("B. LƯU TRỮ", ("sto",)), ("C. QUẢN TRỊ", ("mgmt",)))
TAX = 0.1


def build(outcome: Outcome, kind: str) -> bytes:
    """`kind` is "cloud" or "onprem"."""
    stream = io.BytesIO()
    writer = Writer(outcome, kind, stream)
    writer.write()
    return stream.getvalue()


class Writer:
    def __init__(self, outcome: Outcome, kind: str, stream: io.BytesIO) -> None:
        self.outcome, self.kind = outcome, kind
        self.input, self.result = outcome.normalized_input, outcome.results
        self.cloud = self.result["cloud"]
        self.sites = self.result["layout"] == "sites"
        self.book = Book(stream, self.input["title"])
        self.a = self.input["assumptions"]
        self.taken: set[str] = set()
        self.refs: dict[str, dict[str, str]] = {}  # item code: column ranges on its sheet
        self.at: dict[str, str] = {}  # named cells on the ATTT sheet

    def write(self) -> None:
        # Sheets appear in the order they are added, but the summary needs the cells of the others.
        items = self.result["items"]
        reserved = ["Tổng hợp", "Danh mục", "Danh mục DC1", "Danh mục DR", "Quy đổi", "Đấu nối, tủ rack", "Mô hình", "Mô hình đấu nối", "Đáp ứng cấp độ", "ATTT", "Câu hỏi khách hàng", "Giả định"]
        self.taken = {r.casefold() for r in reserved}
        names = {i["code"]: self._name(i["code"]) for i in items}
        for item in items:
            self._plan(item, names[item["code"]])
        self.plan_security()
        if self.kind == "cloud":
            self.summary()
            self.offer()
        else:
            self.hardware_summary()
            for site in self.result["onprem"]:
                self.parts(site)
            self.conversion()
            self.wiring()
        self.compliance()
        self.drawings()
        self.security()
        for item in items:
            self.item(item, names[item["code"]])
        if self.kind == "onprem":
            self.questions()
        self.assumptions()
        self.book.close()

    def _name(self, wanted: str) -> str:
        name, number = wanted[:31], 2
        while name.casefold() in self.taken or name.casefold() == "history":
            name, number = f"{wanted[:27]} ({number})", number + 1
        self.taken.add(name.casefold())
        return name

    # ---- machine lists -------------------------------------------------------------------

    def _plan(self, item: dict[str, Any], sheet: str) -> None:
        """Fix the columns and rows of an item sheet before any other sheet points at it."""
        machines = item["machines"]
        fields = ["index", "zone", "code", "name"]
        if self.sites or any(m["function"] for m in machines):
            fields.append("function")
        fields += ["vcpu", "ram_gb"]
        if not self.sites or any(m["gpu"] for m in machines):
            fields.append("gpu")
        fields += ["os_gb", "data_gb"]
        if self.sites:
            fields.append("disk")
        fields.append("storage")
        if any(m["note"] for m in machines):
            fields.append("note")
        first = 5
        last = first + len(machines) - 1
        if self.sites:
            used = [s for s in SECTIONS if any(m["zone"] in s[1] for m in machines)]
            last += 1 + (len(used) - 1) * 3  # heading rows, and a subtotal and gap between sections
        quoted = "'" + sheet.replace("'", "''") + "'"
        ref = {f: f"{quoted}!{col(i)}{first}:{col(i)}{last}" for i, f in enumerate(fields)}
        self.refs[item["code"]] = ref | {"_fields": fields, "_first": first, "_last": last, "_sheet": quoted}

    def item(self, item: dict[str, Any], name: str) -> None:
        ref = self.refs[item["code"]]
        fields: list[str] = ref["_fields"]
        looks = {"index": ("STT", 5), "zone": ("Vùng", 10), "code": ("Mã máy", 11), "name": ("Tên máy chủ", 42), "function": ("Chức năng", 40), "vcpu": ("vCPU", 8), "ram_gb": ("RAM (GB)", 10), "gpu": ("GPU", 28), "os_gb": ("Disk OS (GB)", 12), "data_gb": ("Disk dữ liệu (GB)", 15), "disk": ("Tổng disk (GB)", 14), "storage": ("Loại lưu trữ", 14), "note": ("Ghi chú", 28)}
        sheet = self.book.sheet(name, [looks[f][1] for f in fields])
        where = " · DR" if item["site"] == "dr" else " · DC1" if self.sites else ""
        sheet.title(f"{item['code']} — {item['name'].upper()}{where}", "Ô màu cam nhạt: dung lượng đề xuất, cần xác nhận. Disk OS là Block SSD.")
        sheet.header(4, [looks[f][0] for f in fields])
        sheet.raw.freeze_panes(4, 4)
        place = {f: i for i, f in enumerate(fields)}
        numeric = [f for f in ("vcpu", "ram_gb", "os_gb", "data_gb", "disk") if f in place]
        row = 5
        subtotals: list[int] = []

        def total(label: str, start: int, end: int, machines: list[dict[str, Any]], grand: bool = False) -> None:
            for i in range(len(fields)):
                sheet.put(row, i, "", "total")
            sheet.put(row, place["name"], label, "total")
            for f in numeric:
                letter = col(place[f])
                formula = "=" + "+".join(f"{letter}{r}" for r in subtotals) if grand else f"=SUM({letter}{start}:{letter}{end})"
                sheet.calc(row, place[f], formula, sum(self._value(m, f) for m in machines), "total_number")
            count = sum(m["vcpu"] > 0 for m in machines)
            if "function" in place:
                cpu = col(place["vcpu"])
                span = f'COUNTIFS({cpu}5:{cpu}{ref["_last"]},">0",{col(place["storage"])}5:{col(place["storage"])}{ref["_last"]},"?*")' if grand else f'COUNTIF({cpu}{start}:{cpu}{end},">0")'
                sheet.calc(row, place["function"], f'={span}&" máy ảo"', f"{count} máy ảo", "total")
            if "gpu" in place and not grand:
                letter = col(place["gpu"])
                sheet.calc(row, place["gpu"], f'=COUNTIF({letter}{start}:{letter}{end},"?*")&" GPU"', f"{sum(bool(m['gpu']) for m in machines)} GPU", "total")

        blocks = [(t, [m for m in item["machines"] if m["zone"] in zones]) for t, zones in SECTIONS] if self.sites else [("", item["machines"])]
        blocks = [b for b in blocks if b[1]]
        for number, (heading, machines) in enumerate(blocks):
            if heading:
                if number:
                    row += 1
                sheet.merge(row, 0, len(fields) - 1, heading, "section")
                row += 1
            start = row
            for index, m in enumerate(machines, 1):
                for f in fields:
                    c = place[f]
                    if f == "zone":
                        sheet.put(row, c, ZONES[m["zone"]][0], "center", ZONE_FILL[m["zone"]])
                    elif f == "disk":
                        sheet.calc(row, c, f"={col(place['os_gb'])}{row}+{col(place['data_gb'])}{row}", self._value(m, f))
                    elif f in ("index", "code"):
                        sheet.put(row, c, index if f == "index" else m["code"], "center")
                    elif f == "storage":
                        sheet.put(row, c, STORAGES[m["storage"]], "center")
                    elif f in ("name", "function", "gpu", "note"):
                        sheet.put(row, c, m[f])
                    else:
                        sheet.put(row, c, m[f] or None, "number", PROPOSED if f == "data_gb" and m["proposed"] else None)
                texts = [(m[f], looks[f][1]) for f in ("name", "function", "gpu", "note") if f in place]
                sheet.fit(row, texts)
                row += 1
            total("Cộng", start, row - 1, machines)
            subtotals.append(row)
            row += 1
        if self.sites:
            total("TỔNG", 0, 0, item["machines"], grand=True)
        sheet.one_page()
        self._picture(sheet, item_scene(item), 4, len(fields) + 1, 900)

    @staticmethod
    def _value(machine: dict[str, Any], f: str) -> int:
        return machine["os_gb"] + machine["data_gb"] if f == "disk" else machine[f]

    def _picture(self, sheet: Sheet, scene: Scene, row: int, column: int, wide: float) -> None:
        content, w, h = png(scene)
        sheet.picture(row, column, content, (w, h), wide, scene.name)

    def _item_formulas(self, item: dict[str, Any]) -> dict[str, str]:
        r = self.refs[item["code"]]
        pick = f'{r["storage"]},"?*"'
        gpu = f'=COUNTIF({r["gpu"]},"?*")' if "gpu" in r else ""
        if gpu and self.sites:
            gpu = f'=COUNTIFS({r["gpu"]},"?*",{pick})'  # skips the subtotal rows, which have no storage type
        return {
            "machines": f'=COUNTIFS({r["vcpu"]},">0",{pick})',
            "vcpu": f'=SUMIF({pick},{r["vcpu"]})',
            "ram_gb": f'=SUMIF({pick},{r["ram_gb"]})',
            "gpu": gpu,
            "ssd_gb": f'=SUMIF({pick},{r["os_gb"]})+SUMIF({r["storage"]},"Block SSD",{r["data_gb"]})',
            "hdd_gb": f'=SUMIF({r["storage"]},"Block HDD",{r["data_gb"]})',
            "s3_gb": f'=SUMIF({r["storage"]},"Object (S3)",{r["data_gb"]})',
        }

    # ---- cloud summary and price list ----------------------------------------------------

    def summary(self) -> None:
        sheet = self.book.sheet("Tổng hợp", [8, 46, 9, 10, 12, 8, 15, 15, 15, 17, 34])
        note = self.input["note"] or f"Cấp độ {self.input['level']}. Số liệu lấy từ các sheet hạng mục bằng công thức."
        sheet.title(self.input["title"].upper(), note)
        sheet.header(4, ["Mã", "Hạng mục", "Số máy", "vCPU", "RAM (GB)", "GPU", "Block SSD (GB)", "Block HDD (GB)", "Object S3 (GB)", "Tổng lưu trữ (GB)", "Ghi chú"])
        sheet.raw.freeze_panes(4, 2)
        row = 5
        backup = self.cloud["backup"]

        def line(code: str, name: str, values: dict[str, int], formulas: dict[str, str], note: str = "") -> None:
            nonlocal row
            sheet.put(row, 0, code, "center")
            sheet.put(row, 1, name)
            for c, key in enumerate(TOTAL_KEYS, 2):
                if formulas.get(key):
                    sheet.calc(row, c, formulas[key], values.get(key, 0))
                else:
                    sheet.put(row, c, values.get(key, 0), "number")
            sheet.calc(row, 9, f"=G{row}+H{row}+I{row}", values["ssd_gb"] + values["hdd_gb"] + values["s3_gb"])
            sheet.put(row, 10, note)
            sheet.fit(row, [(name, 46), (note, 34)])
            row += 1

        def add(label: str, formula: Any, values: dict[str, int]) -> int:
            nonlocal row
            sheet.put(row, 0, "", "total")
            sheet.put(row, 1, label, "total")
            for c, key in enumerate((*TOTAL_KEYS, "storage_gb"), 2):
                sheet.calc(row, c, formula(col(c)), values[key], "total_number")
            sheet.put(row, 10, "", "total")
            row += 1
            return row - 1

        ends = []
        for site, heading in (("dc", "A. DC1 — TRUNG TÂM DỮ LIỆU CHÍNH"), ("dr", "B. DR — TRUNG TÂM DỮ LIỆU DỰ PHÒNG")):
            members = [i for i in self.result["items"] if i["site"] == site]
            if not members:
                continue
            if self.sites:
                sheet.merge(row, 0, 10, heading, "section")
                row += 1
            start = row
            for item in members:
                held = item.get("backup_gb") or 0
                line(item["code"], item["name"], item["totals"], self._item_formulas(item), f"Gồm kho sao lưu {show(held)} GB" if held else "")
            fw = self.cloud["firewall_totals"][site]
            own = [f"fw_{site}_{k}" for k in ("count", "vcpu", "ram", "disk")]
            line("ATTT", "Tường lửa (tham chiếu FortiGate)", fw, dict(zip(("machines", "vcpu", "ram_gb", "ssd_gb"), (f"={self.at[o]}" for o in own), strict=True)), "Mỗi lớp một cặp HA")
            if site == "dc" and backup["extra_gb"]:
                line("ATTT", "Kho sao lưu bổ sung", {"ssd_gb": 0, "hdd_gb": 0, "s3_gb": backup["extra_gb"]}, {"s3_gb": f"={self.at['extra']}"}, "Cho hạng mục chưa có kho: " + ", ".join(m["code"] for m in backup["missing"]))
            if backup["offsite_gb"] and site == ("dr" if self.sites else "dc"):
                line("ATTT", "Bản sao cách biệt dữ liệu sao lưu", {"ssd_gb": 0, "hdd_gb": 0, "s3_gb": backup["offsite_gb"]}, {"s3_gb": f"={self.at['offsite']}"}, "Object S3, không sửa xoá được, đặt ở trung tâm dữ liệu khác")
            if self.sites:
                end = row - 1
                ends.append(add(f"Cộng {'DC1' if site == 'dc' else 'DR'}", lambda c, a=start, b=end: f"=SUM({c}{a}:{c}{b})", self.cloud[f"{site}_total"]))
                row += 1
            else:
                last = row - 1
                self.total_row = add("TỔNG", lambda c, a=start, b=last: f"=SUM({c}{a}:{c}{b})", self.cloud["total"])
        if self.sites:
            self.total_row = add("TỔNG", lambda c: "=" + "+".join(f"{c}{r}" for r in ends), self.cloud["total"])
        row += 1
        sheet.put(row, 0, "LOẠI LƯU TRỮ", "heading")
        for kind, text in (
            ("Block SSD", "Ổ OS của mọi máy; tường lửa; ổ dữ liệu máy ứng dụng, CSDL, GPU; Persistent Volume K8s"),
            ("Block HDD", "Ổ dữ liệu máy lưu trữ tệp, máy chủ sao lưu: dung lượng lớn, ưu tiên giá"),
            ("Object S3", "Kho lưu trữ đối tượng, lưu trữ lâu dài, kho sao lưu không gắn vào máy"),
        ):
            row += 1
            sheet.put(row, 0, kind, "center")
            sheet.merge(row, 1, 10, text)

    def offer(self) -> None:
        """Everything to ask a provider a price for, with quantities taken from the summary."""
        sheet = self.book.sheet("Danh mục", [6, 40, 52, 12, 12, 18, 10, 20, 34])
        sheet.title("DANH MỤC DỊCH VỤ CLOUD ĐỂ LẤY BÁO GIÁ", "Điền đơn giá vào ô màu cam nhạt, thành tiền tự tính. Số lượng lấy từ sheet Tổng hợp và ATTT.")
        sheet.header(4, ["STT", "Hạng mục", "Yêu cầu tối thiểu", "ĐVT", "Số lượng", "Đơn giá một tháng (đồng)", "Số tháng", "Thành tiền (đồng)", "Ghi chú"])
        sheet.raw.freeze_panes(4, 2)
        t, r = self.cloud["total"], self.total_row
        s, p = self.cloud["services"], self.cloud["protection"]
        chosen = self.result["solutions"]
        groups: list[tuple[str, list[tuple[str, str, str, Any, str | None, str]]]] = [
            ("Tài nguyên tính toán, lưu trữ", [
                ("vCPU", "Không chia sẻ quá tỷ lệ nhà cung cấp cam kết", "vCPU", t["vcpu"], f"='Tổng hợp'!D{r}", "Gồm máy ảo tường lửa"),
                ("RAM", "", "GB", t["ram_gb"], f"='Tổng hợp'!E{r}", ""),
                ("GPU", "; ".join(sorted({m["gpu"] for i in self.result["items"] for m in i["machines"] if m["gpu"]})) + " hoặc tương đương", "GPU", t["gpu"], f"='Tổng hợp'!F{r}", ""),
                ("Block SSD", "Cam kết IOPS và độ trễ", "GB", t["ssd_gb"], f"='Tổng hợp'!G{r}", ""),
                ("Block HDD", "", "GB", t["hdd_gb"], f"='Tổng hợp'!H{r}", ""),
                ("Object S3", "Hỗ trợ khóa đối tượng, không sửa xoá được", "GB", t["s3_gb"], f"='Tổng hợp'!I{r}", "Gồm kho sao lưu và bản sao cách biệt"),
                ("Hệ điều hành máy ảo", "Có hỗ trợ của hãng; bỏ nếu dùng bản cộng đồng", "máy", s["machines"] + s["dr_machines"], None, ""),
            ]),
            ("Đường truyền", [(li["name"], f"{show(li['gbps'])} Gbps mỗi kênh; {li['plan']}", "kênh", li["count"], None, li["note"]) for li in self.cloud["links"]]),
            ("Bảo mật", [
                *[(f"License {f['layer'].split('· ')[-1]}", f"FortiGate-{f['model']} hoặc tương đương; IPS, chống mã độc, lọc ứng dụng", "máy", f["count"], None, f["layer"].split("· ")[0] if self.sites else "") for f in self.cloud["firewalls"]],
                *[row for key, *row in self._service_offers(s, p) if key in chosen],
                ("Sao lưu", "Phần mềm, lịch tự động, khôi phục thử định kỳ", "máy", s["machines"] + s["dr_machines"], None, "Dung lượng đã tính ở Object S3"),
            ]),
        ]
        row, sums, index = 5, [], 0
        for heading, lines in groups:
            sheet.merge(row, 0, 8, heading.upper(), "section")
            row += 1
            start = row
            for name, spec, unit, quantity, formula, note in lines:
                if not quantity:
                    continue
                index += 1
                sheet.put(row, 0, index, "center")
                sheet.put(row, 1, name)
                sheet.put(row, 2, spec)
                sheet.put(row, 3, unit, "center")
                if formula:
                    sheet.calc(row, 4, formula, quantity)
                else:
                    sheet.put(row, 4, quantity, "number")
                sheet.put(row, 5, None, "number", PROPOSED)
                sheet.put(row, 6, 12, "number", PROPOSED)
                sheet.calc(row, 7, f"=E{row}*F{row}*G{row}", 0)
                sheet.put(row, 8, note)
                sheet.fit(row, [(name, 40), (spec, 52), (note, 34)])
                row += 1
            self._money(sheet, row, 7, 8, f"Cộng {heading.lower()}", f"=SUM(H{start}:H{row - 1})")
            sums.append(f"H{row}")
            row += 1
        self._grand(sheet, row, 7, 8, sums)

    def _service_offers(self, s: dict[str, Any], p: dict[str, Any]) -> list[tuple[Any, ...]]:
        months = "Lưu trực tuyến 3 tháng, lưu trữ 12 tháng"
        return [
            ("waf", "WAF, cân bằng tải", f"{show(p['waf_gbps'])} Gbps HTTPS; {show(p['waf_rps'])} yêu cầu/giây; {p['domains']} ứng dụng", "gói", 2 if self.sites else 1, None, "Mỗi trung tâm dữ liệu một gói" if self.sites else ""),
            ("ddos", "Chống DDoS", f"Hấp thụ ≥ {show(p['ddos_gbps'])} Gbps; lưu lượng sạch {show(p['clean_gbps'])} Gbps; luôn bật", "gói", 1, None, ""),
            ("siem", "SIEM, giám sát tập trung", f"{s['targets']} nguồn log", "EPS", s["eps"], None, months),
            ("pam", "PAM", f"{s['targets']} máy đích; ghi phiên quản trị", "người", s["admins"], None, ""),
            ("mfa", "Xác thực 2 yếu tố", "Cho tài khoản quản trị", "người", s["admins"], None, ""),
            ("edr", "Chống mã độc, EDR", "Máy chủ và máy quản trị", "máy", s["endpoints"], None, ""),
            ("dbf", "Tường lửa cơ sở dữ liệu", "Giám sát, chặn truy vấn, ghi nhật ký", "máy", s["databases"], None, ""),
            ("dlp", "Chống thất thoát dữ liệu (DLP)", "Agent máy chủ và máy quản trị", "license", s["dlp_licenses"], f"={self.at['dlp']}", "Cách tính ở sheet ATTT"),
            ("scan", "Rà quét lỗ hổng", f"{p['domains']} ứng dụng web", "IP", s["targets"], None, ""),
            ("patch", "Quản lý bản vá", "Kho bản vá nội bộ", "máy", s["machines"], None, ""),
            ("nms", "Giám sát hạ tầng (NMS)", "CPU, RAM, ổ đĩa, mạng, dịch vụ", "đối tượng", s["monitored"], None, ""),
        ]

    def _money(self, sheet: Sheet, row: int, at: int, last: int, label: str, formula: str, value: float = 0) -> None:
        for c in range(last + 1):
            sheet.put(row, c, "", "total")
        sheet.put(row, 1, label, "total")
        sheet.calc(row, at, formula, value, "total_number")

    def _grand(self, sheet: Sheet, row: int, at: int, last: int, sums: list[str]) -> None:
        letter = col(at)
        self._money(sheet, row, at, last, "CỘNG TRƯỚC THUẾ", "=" + "+".join(sums))
        self._money(sheet, row + 1, at, last, "THUẾ GTGT", f"={letter}{row}*{col(at - 1)}{row + 1}")
        sheet.put(row + 1, at - 1, TAX, "percent", PROPOSED)
        self._money(sheet, row + 2, at, last, "TỔNG CỘNG", f"={letter}{row}+{letter}{row + 1}")
        sheet.put(row + 3, 1, "Thuế suất là giả định, kiểm tra theo quy định tại thời điểm báo giá.", "note")

    # ---- on-premises ---------------------------------------------------------------------

    def hardware_summary(self) -> None:
        sites = self.result["onprem"]
        sheet = self.book.sheet("Tổng hợp", [52, 18, 18, 18, 60])
        sheet.title(self.input["title"].upper() + " — PHƯƠNG ÁN ON-PREM", self.input["note"] or f"Cấp độ {self.input['level']}. Chưa chọn hãng: mọi dòng ghi yêu cầu tối thiểu.")
        names = [s["name"] for s in sites]
        head = ["Chỉ tiêu", *names, *([""] if len(sites) == 1 else []), "Tổng", "Ghi chú"]
        sheet.header(4, head)
        sheet.raw.freeze_panes(4, 1)
        first = 1
        total = len(head) - 2
        lines: list[tuple[str, str, str]] = [
            ("NHU CẦU MÁY ẢO", "", ""),
            ("Máy ảo ứng dụng", "vms", "Theo danh sách máy của từng hạng mục"),
            ("Máy ảo quản trị, ATTT chạy thêm", "extra_vms", "Trên cloud do nhà cung cấp lo, on-prem phải tự chạy: SIEM, PAM, NMS, bản vá, NTP"),
            ("vCPU, chưa gồm máy GPU", "all_vcpu", ""),
            ("RAM (GB), chưa gồm máy GPU", "ram_gb", ""),
            ("PHẦN CỨNG CẦN MUA", "", ""),
            ("Server ảo hoá", "hosts", "Cách tính ở sheet Quy đổi"),
            ("Server GPU", "gpu_hosts", ""),
            ("Node lưu trữ đối tượng", "object_nodes", ""),
            ("Server sao lưu", "backup_servers", "Đặt riêng khỏi storage chính"),
            ("Storage", "arrays", ""),
            ("Tường lửa", "firewalls", ""),
            ("WAF, cân bằng tải", "adc", ""),
            ("Switch leaf hoặc lõi", "leaves", ""),
            ("Switch spine", "spines", "Chỉ cần khi một cặp switch lõi không đủ cổng"),
            ("Switch SAN", "fc_switches", ""),
            ("Switch WAN", "wan_switches", ""),
            ("Switch quản trị", "oob", ""),
            ("DUNG LƯỢNG DÙNG ĐƯỢC SAU TĂNG TRƯỞNG (TB)", "", ""),
            ("SSD cho máy ảo, CSDL", "ssd_usable_tb", "Đã chừa khoảng trống, chưa tính nén"),
            ("HDD cho tệp", "hdd_usable_tb", ""),
            ("Lưu trữ đối tượng S3", "object_usable_tb", ""),
            ("Kho sao lưu", "backup_usable_tb", ""),
            ("PHÒNG MÁY", "", ""),
            ("Tủ rack 42U", "racks", ""),
            ("Không gian (U)", "rack_units", ""),
            ("Công suất (kW)", "power_kw", "Ước lượng theo loại thiết bị, chưa theo model"),
        ]
        row = 5
        for name, key, note in lines:
            if not key:
                sheet.merge(row, 0, len(head) - 1, name, "section")
                row += 1
                continue
            values = [s["app_vcpu"] + s["db_vcpu"] if key == "all_vcpu" else s[key] for s in sites]
            if any(values):
                look = "decimal" if any(isinstance(v, float) for v in values) else "number"
                sheet.put(row, 0, name)
                for c in range(first, total):
                    sheet.put(row, c, values[c - first] if c - first < len(values) else None, look)
                sheet.calc(row, total, f"=SUM({col(first)}{row}:{col(total - 1)}{row})", sum(values), "total_decimal" if look == "decimal" else "total_number")
                sheet.put(row, total + 1, note)
                sheet.fit(row, [(name, 52), (note, 60)])
                row += 1
        offsite = self.cloud["backup"]["offsite_gb"]
        if offsite and not self.sites:
            sheet.merge(row + 1, 0, len(head) - 1, f"Cần thêm nơi đặt bản sao cách biệt {show(offsite)} GB ngoài DC1: thiết bị riêng hoặc thuê dịch vụ.", "plain")

    def parts(self, site: dict[str, Any]) -> None:
        name = f"Danh mục {site['name']}" if self.sites else "Danh mục"
        widths = [6, 40, 64, 11, 9, 18, 20, 48, 26]
        sheet = self.book.sheet(name, widths)
        sheet.title(f"DANH MỤC THIẾT BỊ, PHỤ KIỆN, LICENSE, DỊCH VỤ — {site['name']}", "Điền đơn giá vào ô màu cam nhạt, thành tiền tự tính. Số lượng do tool tính từ danh sách máy; muốn đổi thì sửa trong tool rồi xuất lại để phụ kiện khớp theo.")
        sheet.header(4, ["STT", "Hạng mục", "Yêu cầu kỹ thuật tối thiểu", "ĐVT", "Số lượng", "Đơn giá (đồng)", "Thành tiền (đồng)", "Căn cứ số lượng", "Hãng, model chào"])
        sheet.raw.freeze_panes(4, 2)
        row, sums, index = 5, [], 0
        sections = list(dict.fromkeys(p["section"] for p in site["parts"]))
        for number, section in enumerate(sections, 1):
            sheet.merge(row, 0, 8, f"{number}. {section.upper()}", "section")
            row += 1
            start = row
            for part in (p for p in site["parts"] if p["section"] == section):
                index += 1
                sheet.put(row, 0, index, "center")
                sheet.put(row, 1, part["name"])
                sheet.put(row, 2, part["spec"])
                sheet.put(row, 3, part["unit"], "center")
                sheet.put(row, 4, part["qty"], "number")
                sheet.put(row, 5, None, "number", PROPOSED)
                sheet.calc(row, 6, f"=E{row}*F{row}", 0)
                sheet.put(row, 7, part["reason"])
                sheet.put(row, 8, "")
                sheet.fit(row, [(part["name"], 40), (part["spec"], 64), (part["reason"], 48)])
                row += 1
            self._money(sheet, row, 6, 8, f"Cộng mục {number}", f"=SUM(G{start}:G{row - 1})")
            sums.append(f"G{row}")
            row += 1
        self._grand(sheet, row, 6, 8, sums)

    def conversion(self) -> None:
        """Live maths from machines to hosts and disks: change an orange cell and the counts follow."""
        sites, a = self.result["onprem"], self.a
        sheet = self.book.sheet("Quy đổi", [58, *[16] * len(sites), 14, 70])
        sheet.title("QUY ĐỔI TỪ MÁY ẢO SANG PHẦN CỨNG", "Ô màu cam nhạt là giả định, đổi được để xem số server và số ổ thay đổi. Danh mục thiết bị không tự đổi theo: chốt xong hãy nhập lại vào tool.")
        sheet.header(4, ["Chỉ tiêu", *[s["name"] for s in sites], "Đơn vị", "Cách tính"])
        sheet.raw.freeze_panes(4, 1)
        design = self.input["storage_design"]
        row = 5
        where: dict[str, int] = {}
        unit_at = 1 + len(sites)

        def section(text: str) -> None:
            nonlocal row
            sheet.merge(row, 0, unit_at + 1, text, "section")
            row += 1

        def line(key: str, name: str, unit: str, values: list[float], how: str, formula: str = "", given: bool = False) -> None:
            """`formula` names other lines in braces, such as {need_cores}."""
            nonlocal row
            where[key] = row
            sheet.put(row, 0, name)
            for c, value in enumerate(values, 1):
                look = "decimal" if not float(value).is_integer() else "number"
                if formula:
                    sheet.calc(row, c, "=" + formula.format(**{k: f"{col(c)}{r}" for k, r in where.items()}), value, look, None)
                else:
                    sheet.put(row, c, value, look, PROPOSED if given else None)
            sheet.put(row, unit_at, unit, "center")
            sheet.put(row, unit_at + 1, how)
            sheet.fit(row, [(name, 58), (how, 70)])
            row += 1

        def same(key: str) -> list[float]:
            return [a[key]] * len(sites)

        def of(key: str) -> list[float]:
            return [s[key] for s in sites]

        def up(text: str) -> str:
            return f"ROUNDUP(ROUND({text},6),0)"

        section("1. SERVER ẢO HOÁ")
        line("app", "vCPU máy ứng dụng, quản trị", "vCPU", of("app_vcpu"), "Cộng từ danh sách máy, gồm máy ảo quản trị và ATTT")
        line("db", "vCPU máy CSDL, AI không có GPU", "vCPU", of("db_vcpu"), "Cộng từ danh sách máy")
        line("ram", "RAM máy ảo", "GB", of("ram_gb"), "Cộng từ danh sách máy, chưa gồm máy GPU")
        line("growth", "Dự phòng tăng trưởng hết vòng đời", "%", same("growth_pct"), DEFAULTS["growth_pct"][3], given=True)
        line("app_ratio", "vCPU trên một core, máy ứng dụng", "", same("app_vcpu_per_core"), DEFAULTS["app_vcpu_per_core"][3], given=True)
        line("db_ratio", "vCPU trên một core, máy CSDL", "", same("db_vcpu_per_core"), DEFAULTS["db_vcpu_per_core"][3], given=True)
        line("cores", "Core mỗi server", "core", same("host_cores"), DEFAULTS["host_cores"][3], given=True)
        line("memory", "RAM mỗi server", "GB", same("host_ram_gb"), DEFAULTS["host_ram_gb"][3], given=True)
        line("target", "Tải tối đa khi hỏng một server", "%", same("load_target_pct"), DEFAULTS["load_target_pct"][3], given=True)
        line("spare", "Server dự phòng", "server", same("spare_hosts"), DEFAULTS["spare_hosts"][3], given=True)
        line("least", "Số server tối thiểu của cụm", "server", of("min_cluster"), "Cụm HCI cần 4, cụm dùng storage ngoài lấy 3")
        line("need_cores", "Core cần", "core", of("need_cores"), "(vCPU ứng dụng ÷ tỷ lệ + vCPU CSDL ÷ tỷ lệ) × (1 + tăng trưởng)", "({app}/{app_ratio}+{db}/{db_ratio})*(1+{growth}/100)")
        line("need_ram", "RAM cần", "GB", of("need_ram_gb"), "RAM × 1,01 phần phụ trội máy ảo × (1 + tăng trưởng)", "{ram}*1.01*(1+{growth}/100)")
        line("by_cpu", "Số server theo CPU", "server", of("hosts_by_cpu"), f"Core cần ÷ ((core − {HYPERVISOR_CORES} core cho hypervisor) × tải tối đa)", up(f"{{need_cores}}/(({{cores}}-{HYPERVISOR_CORES})*{{target}}/100)"))
        line("by_ram", "Số server theo RAM", "server", of("hosts_by_ram"), f"RAM cần ÷ ((RAM − {HYPERVISOR_RAM_GB} GB cho hypervisor) × tải tối đa)", up(f"{{need_ram}}/(({{memory}}-{HYPERVISOR_RAM_GB})*{{target}}/100)"))
        if design == "hci":
            line("hosts", "Số server ảo hoá", "server", of("hosts"), "Lớn nhất giữa nhu cầu CPU, RAM, số khe ổ đĩa và mức tối thiểu của cụm HCI")
        else:
            line("hosts", "Số server ảo hoá", "server", of("hosts"), "Lớn nhất (theo CPU, theo RAM) + dự phòng, không dưới mức tối thiểu", "MAX(MAX({by_cpu},{by_ram})+{spare},{least})")

        section("2. LƯU TRỮ")
        line("fill", "Mức đầy tối đa", "%", same("fill_target_pct"), DEFAULTS["fill_target_pct"][3], given=True)
        line("raid", "Còn lại sau RAID 6", "%", same("raid_pct"), DEFAULTS["raid_pct"][3], given=True)
        line("ssd", "Dung lượng mỗi ổ SSD", "TB", same("ssd_tb"), DEFAULTS["ssd_tb"][3], given=True)
        line("hdd", "Dung lượng mỗi ổ HDD", "TB", same("hdd_tb"), DEFAULTS["hdd_tb"][3], given=True)
        for key, name, disk in (("ssd", "SSD cho máy ảo, CSDL", "ssd"), ("hdd", "HDD cho tệp", "hdd"), ("backup", "Kho sao lưu", "hdd")):
            values = of(f"{key}_tb")
            if not any(values):
                continue
            line(f"{key}_data", f"{name}: dữ liệu sau tăng trưởng", "TB", values, "Cộng từ danh sách máy × (1 + tăng trưởng), 1 TB = 1000 GB")
            line(f"{key}_usable", f"{name}: dung lượng dùng được cần mua", "TB", of(f"{key}_usable_tb"), "Dữ liệu ÷ mức đầy tối đa", f"{{{key}_data}}/({{fill}}/100)")
            if key == "ssd" and design == "hci":
                line(f"{key}_disks", f"{name}: số ổ", "ổ", of("ssd_disks"), "Hai bản dữ liệu, chia đều các server, mỗi server ít nhất 4 ổ")
            else:
                need = up(f"{{{key}_usable}}/({{raid}}/100)/{{{disk}}}")
                line(f"{key}_disks", f"{name}: số ổ", "ổ", of(f"{key}_disks"), "Dung lượng ÷ RAID ÷ dung lượng ổ, ít nhất 8 ổ, thêm một ổ dự phòng mỗi 24 ổ", f"IF({{{key}_data}}=0,0,MAX(8,{need})+ROUNDUP(MAX(8,{need})/24,0))")
        if any(of("object_tb")):
            line("object_data", "Lưu trữ đối tượng: dữ liệu sau tăng trưởng", "TB", of("object_tb"), "Cộng từ danh sách máy × (1 + tăng trưởng)")
            line("object_usable", "Lưu trữ đối tượng: dùng được cần mua", "TB", of("object_usable_tb"), "Dữ liệu ÷ mức đầy tối đa", "{object_data}/({fill}/100)")
            line("object_nodes", "Lưu trữ đối tượng: số node", "node", of("object_nodes"), f"Erasure coding còn {show(a['ec_pct'])}%, mỗi node tối đa 12 ổ, ít nhất 4 node")
            line("object_disks", "Lưu trữ đối tượng: số ổ", "ổ", of("object_disks"), "Chia đều cho các node")
        if any(of("gpu_hosts")):
            section("3. SERVER GPU")
            line("gpus", "Máy ảo có GPU", "máy", of("gpu_vms"), "Mỗi máy một card")
            line("gpu_cpu", "vCPU của máy GPU", "vCPU", of("gpu_vcpu"), f"Tính {show(a['gpu_vcpu_per_core'])} vCPU trên một core")
            line("gpu_hosts", "Số server GPU", "server", of("gpu_hosts"), f"Lớn nhất theo số card (tối đa {show(a['gpus_per_host'])} mỗi server), theo CPU, theo RAM. Chưa có server dự phòng")
        extra = [(s, e) for s in sites for e in s["extra"]]
        if extra:
            section("MÁY ẢO QUẢN TRỊ, ATTT TOOL TỰ THÊM (hãng xác nhận lại cấu hình)")
            for s, e in extra:
                sheet.put(row, 0, f"{s['name']} · {e['name']}")
                sheet.merge(row, 1, unit_at + 1, f"{e['count']} máy, mỗi máy {e['vcpu']} vCPU, {e['ram_gb']} GB RAM, OS {e['os_gb']} GB, dữ liệu {show(e['data_gb'])} GB")
                row += 1

    def wiring(self) -> None:
        sheet = self.book.sheet("Đấu nối, tủ rack", [34, 34, 10, 16, 26, 28])
        sheet.title("BẢNG ĐẤU NỐI VÀ TỦ RACK", "Số sợi chưa gồm dự phòng. Tốc độ, loại cáp, đầu nối khớp với sheet mô hình đấu nối.")
        row = 4
        for site in self.result["onprem"]:
            sheet.put(row, 0, f"{site['name']}: đấu nối", "heading")
            sheet.header(row + 1, ["Từ", "Đến", "Số sợi", "Tốc độ", "Loại cáp", "Đầu nối, module"])
            row += 2
            for li in site["links"]:
                for c, key in enumerate(("from", "to", "count", "speed", "medium", "connector")):
                    sheet.put(row, c, li[key], "number" if key == "count" else "text")
                sheet.fit(row, [(li["from"], 34), (li["to"], 34), (li["connector"], 28)])
                row += 1
            row += 1
            sheet.put(row, 0, f"{site['name']}: không gian và điện", "heading")
            sheet.header(row + 1, ["Thiết bị", "Số lượng", "U mỗi bộ", "kW mỗi bộ", "Tổng U", "Tổng kW"])
            row += 2
            start = row
            for e in site["layout"]:
                sheet.put(row, 0, e["name"])
                sheet.put(row, 1, e["qty"], "number")
                sheet.put(row, 2, e["u"], "number")
                sheet.put(row, 3, e["kw"], "decimal", PROPOSED)
                sheet.calc(row, 4, f"=B{row}*C{row}", e["qty"] * e["u"])
                sheet.calc(row, 5, f"=B{row}*D{row}", round(e["qty"] * e["kw"], 6), "decimal")
                row += 1
            sheet.put(row, 0, "Cộng", "total")
            for c in (1, 2, 3):
                sheet.put(row, c, "", "total")
            sheet.calc(row, 4, f"=SUM(E{start}:E{row - 1})", site["rack_units"], "total_number")
            sheet.calc(row, 5, f"=SUM(F{start}:F{row - 1})", site["power_kw"], "total_decimal")
            row += 3

    def questions(self) -> None:
        sheet = self.book.sheet("Câu hỏi khách hàng", [6, 110, 40])
        sheet.title("CẦN HỎI KHÁCH HÀNG TRƯỚC KHI CHỐT DANH MỤC", "Mỗi câu ảnh hưởng tới số lượng, chủng loại hoặc phụ kiện.")
        sheet.header(4, ["STT", "Câu hỏi", "Trả lời"])
        asked = list(dict.fromkeys(q for s in self.result["onprem"] for q in s["questions"]))
        for index, question in enumerate(asked, 1):
            sheet.put(index + 4, 0, index, "center")
            sheet.put(index + 4, 1, question)
            sheet.put(index + 4, 2, "")
            sheet.fit(index + 4, [(question, 110)], 22)

    # ---- shared sheets -------------------------------------------------------------------

    def compliance(self) -> None:
        sheet = self.book.sheet("Đáp ứng cấp độ", [6, 38, 20, 20, 54, 40, 26, 22])
        level = self.input["level"]
        sheet.title(f"ĐÁP ỨNG YÊU CẦU AN NINH MẠNG HỆ THỐNG THÔNG TIN CẤP ĐỘ {level}", "Căn cứ: " + self.input["legal_basis"])
        sheet.header(4, ["STT", "Thành phần", "TCVN 14423:2026", "TCVN 11930:2017 (đã thay thế)", "Phương án đáp ứng", "Quy mô, số lượng", "Bên cung cấp", "Trạng thái"])
        sheet.raw.freeze_panes(4, 2)
        colours = {"Đã có trong hồ sơ": "#E2EFDA", "Bổ sung": "#FFF2CC", "Chưa có, cần bổ sung": "#F8CBAD", "Khuyến nghị": "#DDEBF7"}
        for index, r in enumerate(self.result["compliance"], 1):
            row = index + 4
            side = r[self.kind]
            state = side.get("state", r["state"])
            sheet.put(row, 0, index, "center")
            for c, value in enumerate((r["name"], r["clause"], r["old_clause"], side["plan"], side["scale"], side["by"]), 1):
                sheet.put(row, c, value)
            sheet.put(row, 7, state, "center", colours.get(state))
            sheet.fit(row, [(r["name"], 38), (side["plan"], 54), (side["scale"], 40), (side["by"], 26), (r["old_clause"], 20)])
        row = len(self.result["compliance"]) + 6
        notes = ["DR không nằm trong phạm vi bảng này, trừ khi chủ quản xác định cấp độ riêng cho DR."] if self.sites else []
        notes.append("Số khoản lấy từ TCVN 14423:2026, cần đối chiếu bản gốc trước khi đưa vào hồ sơ đề xuất cấp độ. Các yêu cầu về quản lý, nhân sự, quy trình không nằm trong bảng.")
        if level > 3:
            notes.append(f"Cấp độ {level}: bảng mới ở mức cấp độ 3, cần bổ sung theo TCVN 14423:2026 mục {level + 2}.")
        for text in notes:
            sheet.merge(row, 0, 7, text, "plain")
            sheet.fit(row, [(text, 220)])
            row += 1

    def drawings(self) -> None:
        sheet = self.book.sheet("Mô hình", [10])
        sheet.title("MÔ HÌNH PHÂN VÙNG", "Có thể tải bản draw.io từ tool để chỉnh sửa.")
        sheet.one_page()
        self._picture(sheet, zones_scene(self.result, self.input["title"], self.kind), 4, 0, 1700 if self.sites else 1200)
        if self.kind == "onprem":
            sheet = self.book.sheet("Mô hình đấu nối", [10])
            sheet.title("MÔ HÌNH THIẾT BỊ VÀ ĐẤU NỐI", "Màu đường nối cho biết loại cáp, xem phần chú thích trong hình.")
            sheet.one_page()
            row = 4
            for site in self.result["onprem"]:
                scene = hardware_scene(site)
                w, h = scene.size
                self._picture(sheet, scene, row, 0, 1300)
                row += math.ceil(1300 * h / w / 20) + 3

    def plan_security(self) -> None:
        """Rows of the ATTT sheet other sheets refer to."""
        fws = self.cloud["firewalls"]
        row = 6
        spans: dict[str, tuple[int, int]] = {}
        for site in ("dc", "dr"):
            count = sum(f["site"] == site for f in fws)
            if count:
                spans[site] = (row, row + count - 1)
                row += count
        for site, (a, b) in spans.items():
            for key, letter in (("count", "C"), ("vcpu", "G"), ("ram", "H"), ("disk", "I")):
                self.at[f"fw_{site}_{key}"] = f"SUM(ATTT!{letter}{a}:{letter}{b})"
        rows = len(self.cloud["traffic"])
        two = 1 if self.sites else 0
        perf = 0 if self.kind == "onprem" else 11
        traffic = 6 + len(fws) + 2 + perf  # heading of section 2
        self.traffic_row = traffic
        after = traffic + 2 + rows + 2 + two  # first free row under the busy-hour table
        self.replication_row = after + 1 if self.sites else 0
        self.links_row = after + 1 + (7 if self.sites else 0)
        self.protect_row = self.links_row + 1 + len(self.cloud["links"]) + 1
        guard = [r for r in self._protection() if r[0] in self.result["solutions"]]
        self.service_row = self.protect_row + 2 + len(guard) + 1
        services = self._services()
        self.backup_row = self.service_row + 2 + len(services) + 1
        stores = max(1, len(self.cloud["backup"]["own"]) + bool(self.cloud["backup"]["extra_gb"]))
        self.dlp_row = self.backup_row + 2 + stores + 1 + 1
        self.at["extra"] = f"ATTT!C{self.backup_row + 2 + len(self.cloud['backup']['own'])}"
        self.at["offsite"] = f"ATTT!C{self.backup_row + 2 + stores}"
        self.at["dlp"] = f"ATTT!E{self.dlp_row + 2 + len(self.cloud['services']['sensitive']) + 1}"

    def _protection(self) -> list[tuple[str, str, str, str, str, str]]:
        p, need = self.cloud["protection"], show(round(self.cloud["demand_gbps"], 1))
        dr = self.sites
        return [
            ("waf", "WAF", "Thông lượng HTTPS sạch", f"{show(p['waf_gbps'])} Gbps", f"{show(p['dr_waf_gbps'])} Gbps" if dr else "", f"Tải cao điểm có dự phòng ≈ {need} Gbps (mục 2)"),
            ("waf", "WAF", "Số yêu cầu HTTP/giây", f"{show(p['waf_rps'])} RPS", f"{show(p['dr_waf_rps'])} RPS" if dr else "", f"≈ {show(p['requests'])} yêu cầu/giây × dự phòng, làm tròn lên"),
            ("waf", "WAF", "Phiên TLS mới/giây", show(p["tls_per_second"]), show(p["dr_tls_per_second"]) if dr else "", "Bằng một nửa số yêu cầu mỗi giây, giờ đầu ca"),
            ("waf", "WAF", "Số ứng dụng/tên miền bảo vệ", str(p["domains"]), str(p["domains"]) if dr else "", "Theo số tên miền, API của các hạng mục"),
            ("waf", "WAF", "Chức năng", "OWASP Top 10, bot, API, giới hạn tần suất", "Như DC1" if dr else "", "Bố trí trước DMZ, chế độ HA"),
            ("ddos", "Chống DDoS", "Năng lực hấp thụ tấn công L3/L4", f"≥ {show(p['ddos_gbps'])} Gbps", "Mức cơ bản" if dr else "", "Lọc ở mạng nhà mạng/NCC, gấp 10 lần kênh Internet"),
            ("ddos", "Chống DDoS", "Lưu lượng sạch trả về", f"{show(p['clean_gbps'])} Gbps", f"{show(p['dr_clean_gbps'])} Gbps" if dr else "", "Bằng một kênh Internet"),
            ("ddos", "Chống DDoS", "Tấn công lớp ứng dụng (L7)", "Có, kết hợp WAF", "Có, kết hợp WAF" if dr else "", "HTTP flood, slow attack"),
            ("ddos", "Chống DDoS", "Chế độ, thời gian phản ứng", "Luôn bật; giảm thiểu < 1 phút", "Theo dịch vụ" if dr else "", "Không phụ thuộc kích hoạt thủ công"),
        ]

    def _services(self) -> list[tuple[str, str, str, str]]:
        s, p = self.cloud["services"], self.cloud["protection"]
        n = s["machines"]
        names = ", ".join(s["database_names"][:6])
        every = [
            ("siem", "SIEM, giám sát ATTT", f"{s['targets']} nguồn log; {show(s['eps'])} EPS", f"Thu log {n} máy ảo, tường lửa, WAF, các dịch vụ ATTT, log ứng dụng; tương quan, cảnh báo; lưu trực tuyến 3 tháng, lưu trữ 12 tháng"),
            ("pam", "PAM", f"{s['admins']} quản trị viên; {s['targets']} máy đích", "Máy ảo, CSDL, tường lửa, thiết bị quản trị; ghi phiên SSH/RDP/Web, cấp quyền theo phiên, két mật khẩu"),
            ("mfa", "Xác thực 2 yếu tố", f"{s['admins']} tài khoản", "Tài khoản quản trị dùng VPN, PAM, giao diện quản trị"),
            ("edr", "Chống mã độc, EDR", f"{s['endpoints']} máy", f"{n} máy chủ và {s['admin_pcs']} máy quản trị; quản lý tập trung, tự cập nhật"),
            ("dbf", "Tường lửa cơ sở dữ liệu", f"{s['databases']} máy chủ CSDL", (f"{names}; " if names else "") + "giám sát, chặn truy vấn, ghi nhật ký"),
            ("dlp", "DLP", "", "Máy chủ chứa dữ liệu nhạy cảm và máy quản trị (mục 6)"),
            ("scan", "Rà quét lỗ hổng", f"{s['targets']} IP; {p['domains']} ứng dụng web", "Rà quét định kỳ hạ tầng, hệ điều hành, CSDL; ứng dụng web và API theo OWASP"),
            ("patch", "Quản lý bản vá", f"{n} máy chủ", "Kho bản vá nội bộ, container image; kế hoạch vá định kỳ"),
            ("nms", "Giám sát hạ tầng (NMS)", f"{s['monitored']} đối tượng", "CPU, RAM, ổ đĩa, mạng, dịch vụ của mọi máy" + (" ở DC1 và DR" if self.sites else "") + "; cảnh báo; tích hợp SIEM"),
            ("", "Đồng bộ thời gian (NTP)", "2 máy chủ", "Nguồn thời gian chung cho mọi máy, tường lửa, SIEM"),
            ("", "Sao lưu", f"{n} máy ảo" + (f"; {s['k8s_nodes']} node K8s" if s["k8s_nodes"] else "") + f"; {s['databases']} CSDL", "Đề xuất: máy ảo RPO ≤ 24 giờ, RTO ≤ 4 giờ; CSDL sao lưu liên tục RPO ≤ 15 phút; kho không sửa xoá được và bản sao cách biệt (mục 5)"),
        ]
        return [e for e in every if not e[0] or e[0] in self.result["solutions"]]

    def security(self) -> None:
        cloud, a = self.cloud, self.a
        on_cloud = self.kind == "cloud"
        sheet = self.book.sheet("ATTT", [32, 30, 16, 14, 14, 14, 13, 14, 14, 46])
        sheet.title(f"AN NINH MẠNG CẤP ĐỘ {self.input['level']}, ĐƯỜNG TRUYỀN, WAF, CHỐNG DDoS", "Ô màu cam nhạt: số liệu giả định, chỉnh được. " + ("Tường lửa ghi model tham chiếu; dịch vụ khác do nhà cung cấp cloud đề xuất hãng." if on_cloud else "Chưa chọn hãng: ghi yêu cầu tối thiểu."))

        # 1. Firewalls
        fws = cloud["firewalls"]
        sheet.put(4, 0, "1. Tường lửa" + (" (tham chiếu FortiGate-VM hoặc tương đương)" if on_cloud else " phần cứng"), "heading")
        if on_cloud:
            sheet.header(5, ["Vị trí, lớp", "Model tham chiếu", "Số lượng", "vCPU/máy", "RAM/máy (GB)", "Disk/máy (GB)", "Tổng vCPU", "Tổng RAM (GB)", "Tổng disk (GB)", "Ghi chú"])
        else:
            sheet.header(5, ["Vị trí, lớp", "Yêu cầu", "Số lượng", "Tải cần kiểm tra (Gbps)", "Tải tối đa cho phép", "Năng lực tối thiểu (Gbps)", "", "", "", "Ghi chú"])
        row = 6
        for f in fws:
            sheet.put(row, 0, f["layer"])
            sheet.put(row, 2, f["count"], "number")
            sheet.put(row, 9, f["note"])
            if on_cloud:
                sheet.put(row, 1, f"FortiGate-{f['model']}")
                for c, key in ((3, "vcpu"), (4, "ram_gb"), (5, "disk_gb")):
                    sheet.put(row, c, f[key], "number")
                    sheet.calc(row, c + 3, f"=C{row}*{col(c)}{row}", f["count"] * f[key])
            else:
                sheet.put(row, 1, "Threat Protection, kiểm tra SSL")
                sheet.put(row, 3, f["need_gbps"], "decimal")
                sheet.put(row, 4, a["firewall_load_pct"] / 100, "percent", PROPOSED)
                sheet.calc(row, 5, f"=D{row}/E{row}", f["need_gbps"] / (a["firewall_load_pct"] / 100), "decimal")
                sheet.merge(row, 6, 8, "")
            sheet.fit(row, [(f["note"], 46), (f["layer"], 32)])
            row += 1
        sheet.put(row, 0, "Tổng", "total")
        for c in range(1, 10):
            sheet.put(row, c, "", "total")
        sheet.calc(row, 2, f"=SUM(C6:C{row - 1})", sum(f["count"] for f in fws), "total_number")
        if on_cloud:
            for c, key in ((6, "vcpu"), (7, "ram_gb"), (8, "disk_gb")):
                sheet.calc(row, c, f"=SUM({col(c)}6:{col(c)}{row - 1})", sum(f["count"] * f[key] for f in fws), "total_number")
            row += 2
            models = list(dict.fromkeys(f["model"] for f in fws))[:4]
            sheet.merge(row, 0, 1, "Hiệu năng (KVM, SR-IOV; vSPU tắt / bật)", "header")
            for i, model in enumerate(models):
                sheet.merge(row, 2 + i * 2, 3 + i * 2, f"FortiGate-{model}", "header")
            for label, key, unit in (("Firewall (UDP 1518 byte)", "firewall", " Gbps"), ("Phiên mới / giây", "sessions", ""), ("IPsec VPN", "ipsec", " Gbps"), ("IPS (Enterprise Mix)", "ips", " Gbps"), ("NGFW (Enterprise Mix)", "ngfw", " Gbps"), ("Threat Protection", "threat", " Gbps"), ("Kiểm tra SSL inline (TLS 1.2)", "ssl", " Gbps")):
                row += 1
                sheet.merge(row, 0, 1, label)
                for i, model in enumerate(models):
                    off, on = FIREWALLS[model][key]
                    sheet.merge(row, 2 + i * 2, 3 + i * 2, f"{show(off)} / {show(on)}{unit}", "center")
            sheet.put(row + 1, 0, f"Nguồn: {FIREWALL_SOURCE} Đối chiếu bản mới nhất của hãng trước khi chốt.", "note")

        # 2. Traffic
        row = self.traffic_row
        kinds = {t["kind"] for t in cloud["traffic"]}
        amount = {"users": "Người dùng đồng thời", "requests": "Yêu cầu/giây"}
        size = {"users": "Mbps/người", "requests": "KB/yêu cầu"}
        one = next(iter(kinds)) if len(kinds) == 1 else None
        sheet.put(row, 0, "2. Dung lượng đường truyền (ước tính giờ cao điểm)", "heading")
        sheet.header(row + 1, ["Nhóm truy cập", "Căn cứ", amount[one] if one else "Người dùng hoặc yêu cầu mỗi giây", size[one] if one else "Mbps/người hoặc KB/yêu cầu", "Gbps", "Cách tính", "", "", "", "Ghi chú"])
        start = row = row + 2
        for t in cloud["traffic"]:
            sheet.put(row, 0, t["name"])
            sheet.put(row, 1, t["basis"])
            sheet.put(row, 2, t["quantity"], "number", PROPOSED)
            sheet.put(row, 3, t["size"], "decimal", PROPOSED)
            sheet.calc(row, 4, f"=C{row}*D{row}/1000" if t["kind"] == "users" else f"=C{row}*D{row}*8/1000000", t["mbps"] / 1000, "decimal")
            sheet.merge(row, 5, 8, "Người dùng × Mbps" if t["kind"] == "users" else "Yêu cầu × KB × 8")
            sheet.put(row, 9, t["note"])
            sheet.fit(row, [(t["name"], 32), (t["basis"], 30), (t["note"], 46)])
            row += 1

        def total(label: str, formula: str, value: float, factor: float | None = None, note: str = "") -> int:
            nonlocal row
            for c in range(10):
                sheet.put(row, c, "", "total")
            sheet.put(row, 0, label, "total")
            if factor is not None:
                sheet.put(row, 2, factor, "decimal", PROPOSED)
            sheet.calc(row, 4, formula, value, "total_decimal")
            sheet.put(row, 9, note, "total")
            sheet.fit(row, [(label, 30), (note, 46)])
            row += 1
            return row - 1

        peak = total("Tổng tải cao điểm", f"=SUM(E{start}:E{row - 1})" if cloud["traffic"] else "=0", cloud["peak_gbps"])
        grown = total("Dự phòng tăng trưởng, đột biến", f"=E{peak}*C{row}", cloud["demand_gbps"], a["traffic_growth"], "Hệ số nhân với tổng tải")
        if self.sites:
            total("Tải tại DR (dịch vụ chạy song song)", f"=E{grown}*C{row}", cloud["dr_demand_gbps"], a["dr_load_ratio"], "Tỷ lệ so với DC1")
            row = self.replication_row
            rep = cloud["replication"]
            sheet.header(row, ["Kênh nhân bản DC1 – DR", "Căn cứ", "Giá trị", "Ghi chú", *[""] * 6])
            parts = []
            for item in (i for i in self.result["items"] if i["site"] == "dc"):
                r = self.refs[item["code"]]
                parts.append(f'SUMIF({r["zone"]},"DB",{r["data_gb"]})+SUMIFS({r["data_gb"]},{r["storage"]},"Block HDD",{r["zone"]},"<>DB")')
            cells: list[tuple[str, str, Any, str]] = [
                ("Dữ liệu cần nhân bản (GB)", "CSDL, kho dữ liệu, kho tệp Block HDD tại DC1", rep["data_gb"], "=" + "+".join(parts)),
                ("Tỷ lệ thay đổi mỗi ngày", "Giả định", a["change_pct_per_day"] / 100, ""),
                ("Hệ số giờ cao điểm", "Giả định", a["replication_peak"], ""),
            ]
            for i, (label, basis, value, formula) in enumerate(cells, 1):
                sheet.put(row + i, 0, label)
                sheet.put(row + i, 1, basis)
                if formula:
                    sheet.calc(row + i, 2, formula, value)
                else:
                    sheet.put(row + i, 2, value, "percent" if i == 2 else "decimal", PROPOSED)
                sheet.merge(row + i, 3, 9, "")
                sheet.fit(row + i, [(basis, 30)])
            row += 4
            total("Băng thông nhân bản cần", f"=C{row - 3}*C{row - 2}*8*1000/86400*C{row - 1}", rep["mbps"], None, "Đơn vị Mbps. Dữ liệu × tỷ lệ thay đổi × 8000 ÷ 86400 × hệ số cao điểm")

        row = self.links_row
        sheet.header(row, ["Đường truyền", "Đề xuất", "Số kênh", "Gbps/kênh", "Tổng Gbps", "", "", "", "", "Ghi chú"])
        for li in cloud["links"]:
            row += 1
            sheet.put(row, 0, li["name"])
            sheet.put(row, 1, li["plan"])
            sheet.put(row, 2, li["count"], "number")
            sheet.put(row, 3, li["gbps"], "decimal")
            sheet.calc(row, 4, f"=C{row}*D{row}", round(li["count"] * li["gbps"], 6), "decimal")
            sheet.merge(row, 5, 8, "")
            sheet.put(row, 9, li["note"])
            sheet.fit(row, [(li["name"], 32), (li["plan"], 30), (li["note"], 46)])

        # 3. WAF and DDoS
        row = self.protect_row
        sheet.put(row, 0, "3. Năng lực WAF và chống DDoS", "heading")
        row += 1
        sheet.header(row, ["Hạng mục", "Chỉ tiêu", "DC1" if self.sites else "Yêu cầu tối thiểu", "", "", "", "DR" if self.sites else "", "", "", "Căn cứ"])
        for key, name, target, value, dr, basis in self._protection():
            if key not in self.result["solutions"]:
                continue
            row += 1
            sheet.put(row, 0, name)
            sheet.put(row, 1, target)
            sheet.merge(row, 2, 5, value)
            sheet.merge(row, 6, 8, dr)
            sheet.put(row, 9, basis)
            sheet.fit(row, [(target, 30), (basis, 46), (value, 58)])

        # 4. Services
        row = self.service_row
        sheet.put(row, 0, f"4. Dịch vụ an ninh mạng cho cấp độ {self.input['level']}", "heading")
        row += 1
        sheet.header(row, ["Dịch vụ", "Quy mô, số lượng", "Yêu cầu, phạm vi áp dụng", *[""] * 7])
        for key, name, scale, text in self._services():
            row += 1
            sheet.put(row, 0, name)
            if key == "dlp":
                sheet.calc(row, 1, f'=TEXT({self.at["dlp"].split("!")[1]},"0")&" license"', f"{cloud['services']['dlp_licenses']} license", "text")
            else:
                sheet.put(row, 1, scale)
            sheet.merge(row, 2, 9, text)
            sheet.fit(row, [(scale, 30), (text, 140), (name, 32)])

        # 5. Backup
        backup = cloud["backup"]
        row = self.backup_row
        sheet.put(row, 0, "5. Dung lượng sao lưu", "heading")
        row += 1
        sheet.header(row, ["Kho", "Loại", "Dung lượng (GB)", "", "", "", "", "", "", "Cách tính"])
        first = row + 1

        def store(name: str, kind: str, formula: str, value: float, how: str) -> None:
            nonlocal row
            row += 1
            sheet.put(row, 0, name)
            sheet.put(row, 1, kind)
            if formula:
                sheet.calc(row, 2, formula, value)
            else:
                sheet.put(row, 2, value, "number")
            sheet.merge(row, 3, 8, "")
            sheet.put(row, 9, how)
            sheet.fit(row, [(name, 32), (kind, 30), (how, 46)])

        for own in backup["own"]:
            item = next(i for i in self.result["items"] if i["code"] == own["code"])
            r = self.refs[own["code"]]
            cells = [f"{r['_sheet']}!{col(r['_fields'].index('data_gb'))}{n}" for n, m in zip(self._rows(item), item["machines"], strict=True) if m["backup"]]
            store(f"Kho sao lưu {own['code']}", "Đã có trong danh sách máy", "=" + "+".join(cells), own["gb"], "Lấy từ dòng kho sao lưu của hạng mục")
        if backup["extra_gb"]:
            data = "+".join(f'SUMIF({self.refs[m["code"]]["storage"]},"?*",{self.refs[m["code"]]["data_gb"]})' for m in backup["missing"])
            store("Kho sao lưu bổ sung", "Object S3, không sửa xoá được", f"=ROUND({a['backup_factor']}*({data}),-2)", backup["extra_gb"], f"{show(a['backup_factor'])} × dữ liệu {', '.join(m['code'] for m in backup['missing'])} (1 bản đầy đủ + 30 ngày gia tăng); các hạng mục này chưa có kho")
        elif not backup["own"]:
            store("Chưa có dữ liệu cần sao lưu", "", "", 0, "")
        if self.input["offsite_copy"]:
            store("Bản sao cách biệt", "Object S3, đặt tại DR" if self.sites else "Object S3, trung tâm dữ liệu khác", f"=SUM(C{first}:C{row})", backup["offsite_gb"], "Bằng tổng các kho sao lưu; tách tài khoản quản trị")
        else:
            store("Bản sao cách biệt", "Không có trong hồ sơ", "", 0, "Cấp độ 2 trở lên yêu cầu bản sao tách biệt")

        # 6. DLP
        row = self.dlp_row
        sheet.put(row, 0, "6. Cách tính license DLP", "heading")
        row += 1
        sheet.header(row, ["Nhóm máy", "Hạng mục", "", "", "Số máy", "", "", "", "", "Ghi chú"])
        services = cloud["services"]
        start = row + 1
        for label, detail, value in [*[(x["label"], ", ".join(x["codes"]), x["count"]) for x in services["sensitive"]], ("Máy trạm quản trị", "", services["admin_pcs"])]:
            row += 1
            for c in range(10):
                sheet.put(row, c, "")
            sheet.put(row, 0, label)
            sheet.put(row, 1, detail)
            sheet.put(row, 4, value, "number", PROPOSED if label.startswith("Máy trạm") else None)
        row += 1
        for c in range(10):
            sheet.put(row, c, "", "total")
        sheet.put(row, 0, "License DLP đề xuất", "total")
        sheet.put(row, 2, a["dlp_spare_pct"] / 100, "percent", PROPOSED)
        sheet.calc(row, 4, f"=ROUNDUP(ROUND(SUM(E{start}:E{row - 1})*(1+C{row}),6),-1)", services["dlp_licenses"], "total_number")
        sheet.put(row, 9, "Cộng dự phòng rồi làm tròn lên hàng chục", "total")

    def _rows(self, item: dict[str, Any]) -> list[int]:
        """The sheet row of every machine, in the order of item["machines"]."""
        if not self.sites:
            return [5 + i for i in range(len(item["machines"]))]
        rows: dict[int, int] = {}
        row = 5
        for number, (_, zones) in enumerate(s for s in SECTIONS if any(m["zone"] in s[1] for m in item["machines"])):
            row += 2 if number else 1
            for m in (m for m in item["machines"] if m["zone"] in zones):
                rows[id(m)] = row
                row += 1
            row += 1
        return [rows[id(m)] for m in item["machines"]]

    def assumptions(self) -> None:
        sheet = self.book.sheet("Giả định", [50, 14, 14, 80], hidden=True)
        sheet.title("GIẢ ĐỊNH VÀ CẢNH BÁO (dùng nội bộ, xem lại trước khi gửi khách)", f"Công thức {self.outcome.formula_id} {self.outcome.formula_version}")
        sheet.header(4, ["Giả định", "Giá trị", "Đơn vị", "Lý do"])
        row = 4
        for item in self.outcome.assumptions:
            row += 1
            sheet.put(row, 0, item.label)
            sheet.put(row, 1, item.value, "decimal")
            sheet.put(row, 2, item.unit, "center")
            sheet.put(row, 3, item.rationale)
            sheet.fit(row, [(item.label, 50), (item.rationale, 80)])
        row += 2
        sheet.put(row, 0, "Cảnh báo", "heading")
        for finding in self.outcome.warnings:
            row += 1
            sheet.merge(row, 0, 3, finding.message)
            sheet.fit(row, [(finding.message, 155)])
