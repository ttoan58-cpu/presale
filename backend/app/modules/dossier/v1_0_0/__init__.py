"""Sizing dossier, formula version 1.0.0: one machine list, a cloud result and an on-premises result.

RELEASED: do not edit any file of this package. Copy it to a new version and register that instead.
"""

from __future__ import annotations

import sys
from fractions import Fraction
from typing import Any

from app.core.engine import AssumptionUsed, Check, Finding, Formula, Outcome, TraceStep, exact, number
from app.modules.dossier.v1_0_0 import cloud, inputs, level, onprem
from app.modules.dossier.v1_0_0.inputs import DEFAULTS, Dossier

FORMULA_ID = "dossier.infrastructure"
VERSION = "1.0.0"


def show(value: Any) -> str:
    value = exact(value)
    return f"{number(value, 3):,}".translate(str.maketrans(",.", ".,"))


def run(data: Dossier) -> Outcome:
    values: dict[str, Fraction] = {}
    used: list[AssumptionUsed] = []
    given = data.assumptions.model_dump()
    for field, (default, unit, label, rationale, _) in DEFAULTS.items():
        value = given[field] if given[field] is not None else default
        values[field] = exact(value)
        if given[field] is None:
            used.append(AssumptionUsed(field=f"assumptions.{field}", label=label, value=default, unit=unit, rationale=rationale))

    normalized = data.model_dump(mode="json")
    normalized["assumptions"] = {k: number(v) for k, v in values.items()}
    out = Outcome(formula_id=FORMULA_ID, formula_version=VERSION, normalized_input=normalized, results=None, assumptions=used)

    def step(key: str, label: str, expression: str, substitution: str, value: Fraction | int, unit: str) -> None:
        out.trace.append(TraceStep(key=key, label=label, expression=expression, substitution=substitution, value=number(value), unit=unit))

    def warn(code: str, message: str, field: str | None = None) -> None:
        out.warnings.append(Finding(code=code, severity="warning", message=message, field=field))

    layout = "sites" if any(i.site == "dr" for i in data.items) else "items"
    items = cloud.expand(data, layout)
    in_cloud = cloud.size_cloud(data, values, items, step, warn, show)
    sites = [onprem.size_site(s, data, values, in_cloud, items, warn, show) for s in ("dc", "dr") if s == "dc" or layout == "sites"]
    for s in sites:
        name = s["name"]
        step(f"{s['site']}_cores", f"{name}: core cần", "(vCPU ứng dụng ÷ tỷ lệ + vCPU CSDL ÷ tỷ lệ) × tăng trưởng", f"({show(s['app_vcpu'])} ÷ {show(values['app_vcpu_per_core'])} + {show(s['db_vcpu'])} ÷ {show(values['db_vcpu_per_core'])}) × {show(s['growth'])}", exact(s["need_cores"]), "core")
        step(f"{s['site']}_ram", f"{name}: RAM cần", "RAM máy ảo × 1,01 × tăng trưởng", f"{show(s['ram_gb'])} × 1,01 × {show(s['growth'])}", exact(s["need_ram_gb"]), "GB")
        step(f"{s['site']}_hosts", f"{name}: server ảo hoá", "lớn nhất (theo CPU, theo RAM) + dự phòng, không dưới mức tối thiểu của cụm", f"max({s['hosts_by_cpu']}, {s['hosts_by_ram']}) + {show(values['spare_hosts'])}", s["hosts"], "server")
        step(f"{s['site']}_ssd", f"{name}: SSD dùng được", "dữ liệu sau tăng trưởng ÷ mức đầy tối đa", f"{show(s['ssd_tb'])} ÷ {show(values['fill_target_pct'])}%", exact(s["ssd_usable_tb"]), "TB")
        step(f"{s['site']}_power", f"{name}: công suất", "cộng công suất từng thiết bị", "", exact(s["power_kw"]), "kW")
    chosen = data.active_solutions
    table = level.compliance(data.level, chosen, in_cloud, sites, show)
    suggested = level.suggested_level(data.criteria)
    judge_level(data, suggested, table, items, out, warn)
    normalized["solutions"] = chosen
    out.results = {"layout": layout, "level": data.level, "suggested_level": suggested, "items": items, "cloud": in_cloud, "onprem": sites, "compliance": table, "solutions": chosen}
    return out


def judge_level(data: Dossier, suggested: int | None, table: list[dict[str, Any]], items: list[dict[str, Any]], out: Outcome, warn: Any) -> None:
    """Checks a reviewer asks first: is the level right, and does the proposal meet it."""

    def check(code: str, label: str, ok: bool, good: str, bad: str) -> None:
        out.checks.append(Check(code=code, label=label, status="pass" if ok else "fail", detail=good if ok else bad))

    if suggested is None:
        out.checks.append(Check(code="LEVEL", label="Cấp độ đúng tiêu chí", status="not_evaluated", detail="Chưa chọn tiêu chí xác định cấp độ theo Nghị định 331/2026/NĐ-CP."))
    else:
        check("LEVEL", "Cấp độ đúng tiêu chí", data.level >= suggested, f"Tiêu chí đã chọn cho cấp độ {suggested}, hồ sơ làm theo cấp độ {data.level}.", f"Tiêu chí đã chọn cho cấp độ {suggested} nhưng hồ sơ đang làm theo cấp độ {data.level}.")
        if data.level < suggested:
            warn("LEVEL_TOO_LOW", f"Theo tiêu chí đã chọn, hệ thống thuộc cấp độ {suggested}, cao hơn cấp độ {data.level} của hồ sơ.", "level")
    if data.level not in level.REVIEWED_LEVELS:
        warn("LEVEL_NOT_COVERED", f"Tool đã đối chiếu yêu cầu cấp độ 1 đến 3. Với cấp độ {data.level}, bảng đáp ứng mới ở mức cấp độ 3, cần bổ sung theo TCVN 14423:2026 mục {data.level + 2}.", "level")
    if "85/2016" in data.legal_basis or "11930" in data.legal_basis.split("thay thế")[0]:
        warn("OLD_LEGAL_BASIS", "Nghị định 331/2026/NĐ-CP có hiệu lực từ 19/8/2026. Căn cứ cũ chỉ dùng cho hệ thống đầu tư trước 01/7/2026 theo điều khoản chuyển tiếp.", "legal_basis")
    missing = [r["name"] for r in table if r["state"] == level.MISSING]
    check("SOLUTIONS", f"Đủ giải pháp cho cấp độ {min(data.level, 3)}", not missing, "Mọi giải pháp bắt buộc đã có trong hồ sơ.", f"Còn thiếu: {'; '.join(missing)}.")
    if missing:
        warn("SOLUTION_MISSING", f"Cấp độ {data.level} cần thêm: {'; '.join(missing)}.", "solutions")
    zones = {m["zone"] for i in items if i["site"] == "dc" for m in i["machines"]}
    lacking = [name for zone, name, first in (("dmz", "DMZ", 2), ("db", "cơ sở dữ liệu", 3)) if zone not in zones and data.level >= first]
    check("ZONES", "Có đủ vùng mạng", not lacking, "Danh sách máy đã tách các vùng cần có.", f"Chưa có máy nào ở vùng {', '.join(lacking)}. TCVN 14423:2026 yêu cầu tách vùng này.")
    if lacking:
        warn("ZONE_MISSING", f"Chưa có máy nào ở vùng {', '.join(lacking)}, trong khi cấp độ {data.level} yêu cầu tách vùng.", "items")


FORMULA = Formula(
    id=FORMULA_ID,
    version=VERSION,
    name="Hồ sơ sizing cloud và on-prem",
    owner="Chưa phân công",
    description="Từ một danh sách máy: tổng hợp cloud, đường truyền, tường lửa, dịch vụ ATTT, sao lưu, và danh mục thiết bị on-prem.",
    rounding="Làm tròn lên số máy, số ổ, số cổng và băng thông. Kho sao lưu bổ sung làm tròn hàng trăm GB.",
    sources=[cloud.FIREWALL_SOURCE, level.DECREE_SOURCE, level.STANDARD_SOURCE, "Hồ sơ sizing mẫu của đơn vị"],
    input_model=Dossier,
    run=run,
    parts=(inputs, level, cloud, onprem, sys.modules[__name__]),
)
