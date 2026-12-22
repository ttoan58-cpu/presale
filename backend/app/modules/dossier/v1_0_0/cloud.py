"""Cloud side of the dossier: machine list, bandwidth, firewalls, protection services and backup copies.

RELEASED: do not edit. Copy the package to a new version instead.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from fractions import Fraction
from typing import Any

from app.core.engine import ceil, exact, number
from app.modules.dossier.v1_0_0.inputs import STORAGES, ZONES, Dossier

FIREWALL_SOURCE = "FortiGate-VM on Linux KVM Data Sheet FG-VM-KVM-DAT-R31-20261001, trích lại từ hồ sơ mẫu."
# model: vCPU, RAM GB, then (vSPU off, vSPU on) figures in Gbps, except sessions per second
FIREWALLS: dict[str, dict[str, Any]] = {
    "VM08": {"vcpu": 8, "ram_gb": 16, "firewall": (44.2, 110.3), "sessions": (380_000, 251_000), "ipsec": (5.5, 32.5), "ips": (6.1, 6.5), "ngfw": (5, 4.8), "threat": (3.8, 4.2), "ssl": (3.3, 4.5)},
    "VM16": {"vcpu": 16, "ram_gb": 32, "firewall": (65.3, 110.7), "sessions": (684_000, 520_000), "ipsec": (6.9, 42.3), "ips": (11.1, 12.7), "ngfw": (9.3, 10.6), "threat": (7.2, 7.8), "ssl": (6.6, 8.8)},
    "VM32": {"vcpu": 32, "ram_gb": 64, "firewall": (96.7, 111.9), "sessions": (822_000, 423_000), "ipsec": (11.1, 47.3), "ips": (16.1, 22.5), "ngfw": (14.6, 16.8), "threat": (11.5, 13.5), "ssl": (10, 11)},
}
FIREWALL_DISK_GB = 100

LINK_STEPS = [Fraction(n, 1000) for n in (100, 200, 300, 500)] + [Fraction(n) for n in (1, 2, 5, 10, 20, 40, 100, 200, 400)]
ROUND_STEPS = [Fraction(n, 10) for n in (10, 12, 15, 20, 30, 40, 50, 60, 80, 100)]

Step = Callable[..., None]


def step_up(value: Fraction, steps: list[Fraction]) -> Fraction:
    return next((s for s in steps if s >= value), Fraction(ceil(value)))


def round_up(value: Fraction) -> Fraction:
    """Next easy number: 1, 1.2, 1.5, 2, 3, 4, 5, 6, 8 or 10 times a power of ten."""
    if value <= 0:
        return Fraction(0)
    power = Fraction(1)
    while value > power * 10:
        power *= 10
    while value <= power:
        power /= 10
    return step_up(value / power, ROUND_STEPS) * power


def tens_up(value: Fraction) -> int:
    return ceil(value / 10) * 10


def expand(data: Dossier, layout: str) -> list[dict[str, Any]]:
    """Turn each group into numbered machines with a code per zone, as the sample sheets list them."""
    items = []
    for item in data.items:
        counters: dict[str, int] = {}
        machines = []
        for zone in ZONES:
            for group in (g for g in item.groups if g.zone == zone):
                vm = group.vcpu > 0
                for index in range(1, group.count + 1):
                    counters[zone] = counters.get(zone, 0) + 1
                    name = f"{group.name} {index:02d}" if group.count > 1 else group.name
                    if vm and layout == "sites":
                        name += " (DC2)" if item.site == "dr" else " (DC1)"
                    machines.append(
                        {
                            "zone": zone,
                            "code": f"{'DR-' if item.site == 'dr' else ''}{ZONES[zone][1]}-{counters[zone]:02d}",
                            "name": name,
                            "group": group.name,
                            **group.model_dump(include={"function", "vcpu", "ram_gb", "gpu", "os_gb", "data_gb", "proposed", "database", "k8s", "backup", "note"}),
                            "storage": group.storage,
                        }
                    )
        items.append({"code": item.code, "name": item.name, "site": item.site, "machines": machines, "totals": totals(machines)})
    return items


def totals(machines: list[dict[str, Any]]) -> dict[str, int]:
    def stored(kind: str) -> int:
        return sum(m["data_gb"] for m in machines if m["storage"] == kind)

    out = {
        "machines": sum(m["vcpu"] > 0 for m in machines),
        "vcpu": sum(m["vcpu"] for m in machines),
        "ram_gb": sum(m["ram_gb"] for m in machines),
        "gpu": sum(bool(m["gpu"]) for m in machines),
        "ssd_gb": sum(m["os_gb"] for m in machines) + stored("block_ssd"),
        "hdd_gb": stored("block_hdd"),
        "s3_gb": stored("object"),
    }
    return out | {"storage_gb": out["ssd_gb"] + out["hdd_gb"] + out["s3_gb"]}


def add(*parts: dict[str, int]) -> dict[str, int]:
    return {key: sum(p.get(key, 0) for p in parts) for key in ("machines", "vcpu", "ram_gb", "gpu", "ssd_gb", "hdd_gb", "s3_gb", "storage_gb")}


def pick_firewall(demand: Fraction) -> tuple[str, bool] | None:
    """Smallest model whose Threat Protection and SSL inspection both cover the demand.

    Models are tried without vSPU first, because vSPU needs SR-IOV cards from the provider.
    """
    for vspu in (False, True):
        for model, spec in FIREWALLS.items():
            if min(exact(spec["threat"][vspu]), exact(spec["ssl"][vspu])) >= demand:
                return model, vspu
    return None


def size_cloud(data: Dossier, a: dict[str, Fraction], items: list[dict[str, Any]], step: Step, warn: Callable[..., None], show: Callable[[Any], str]) -> dict[str, Any]:
    dc = [m for i in items if i["site"] == "dc" for m in i["machines"]]
    dr = [m for i in items if i["site"] == "dr" for m in i["machines"]]
    has_dr = bool(dr)
    dc_vms, dr_vms = sum(m["vcpu"] > 0 for m in dc), sum(m["vcpu"] > 0 for m in dr)
    chosen = data.chosen

    # 1. Traffic at the busy hour
    traffic, peak, requests = [], Fraction(0), Fraction(0)
    for row in data.traffic:
        mbps = exact(row.quantity) * exact(row.size) * (1 if row.kind == "users" else Fraction(8, 1000))
        peak += mbps / 1000
        requests += exact(row.quantity) * (a["requests_per_user"] if row.kind == "users" else 1)
        traffic.append(row.model_dump() | {"mbps": number(mbps)})
    demand = peak * a["traffic_growth"]
    dr_demand = demand * a["dr_load_ratio"] if has_dr else Fraction(0)
    step("peak", "Tổng tải giờ cao điểm", "cộng tải từng nhóm truy cập", f"{len(traffic)} nhóm", peak, "Gbps")
    step("demand", "Tải có dự phòng", "tổng tải × dự phòng tăng trưởng", f"{show(peak)} × {show(a['traffic_growth'])}", demand, "Gbps")
    if has_dr:
        step("dr_demand", "Tải tại DR", "tải có dự phòng × tỷ lệ DR", f"{show(demand)} × {show(a['dr_load_ratio'])}", dr_demand, "Gbps")
    if not traffic:
        warn("NO_TRAFFIC", "Chưa nhập nhóm truy cập nào, nên đường truyền, tường lửa và WAF chỉ lấy mức nhỏ nhất.", "traffic")

    # 2. Links
    def link(value: float | None, need: Fraction) -> Fraction:
        return exact(value) if value else step_up(need, LINK_STEPS)

    lines = int(a["private_links"])
    private_need = demand * a["private_share_pct"] / 100 if lines else Fraction(0)
    internet_need = demand - private_need
    internet = link(chosen.internet_gbps, internet_need)
    private = link(chosen.private_gbps, private_need)
    step("internet", "Tải qua Internet", "tải có dự phòng − phần đi mạng chuyên dùng", f"{show(demand)} − {show(private_need)}", internet_need, "Gbps")
    if internet < internet_need:
        warn("INTERNET_LINK_LOW", f"Mỗi kênh Internet {show(internet)} Gbps không gánh đủ {show(internet_need)} Gbps khi mất kênh còn lại.", "chosen.internet_gbps")
    if private < private_need:
        warn("PRIVATE_LINK_LOW", f"Mỗi tuyến mạng chuyên dùng {show(private)} Gbps thấp hơn nhu cầu {show(private_need)} Gbps.", "chosen.private_gbps")
    if a["isp_count"] < 2:
        warn("SINGLE_ISP", "Chỉ có một kênh Internet, đứt cáp là mất dịch vụ.", "assumptions.isp_count")
    prefix = "DC1 · " if has_dr else ""
    isp = int(a["isp_count"])
    links = [
        {"key": "internet", "name": f"{prefix}Internet trong nước", "plan": f"{isp} nhà mạng khác nhau, Active-Active", "count": isp, "gbps": number(internet), "note": "Mỗi kênh gánh đủ phần tải Internet, đã tính dự phòng" if internet >= internet_need else "Mất một kênh thì phải giảm tải"},
        {"key": "international", "name": f"{prefix}Internet quốc tế", "plan": "Đi kèm kênh trong nước", "count": isp, "gbps": number(internet / 10), "note": "Cập nhật bản vá, chữ ký, dịch vụ ngoài"},
    ]
    if lines:
        links.append({"key": "private", "name": f"{prefix}Mạng truyền số liệu chuyên dùng", "plan": f"{lines} tuyến cáp độc lập", "count": lines, "gbps": number(private), "note": "Cán bộ truy cập từ cơ quan Đảng, Nhà nước; tăng nếu đo thực tế cao hơn"})
    links.append({"key": "vpn", "name": f"{prefix}VPN quản trị", "plan": "Qua tường lửa lớp biên", "count": 1, "gbps": 0.1, "note": "Quản trị từ xa, xác thực 2 yếu tố"})

    replication = None
    dr_internet = Fraction(0)
    if has_dr:
        dr_internet = link(chosen.dr_internet_gbps, dr_demand)
        copied = sum(m["data_gb"] for m in dc if m["zone"] == "db" or m["storage"] == "block_hdd")
        need = copied * a["change_pct_per_day"] / 100 * 8 * 1000 / 86_400 * a["replication_peak"]
        channel = link(chosen.replication_gbps, need / 1000)
        if channel < need / 1000:
            warn("REPLICATION_LOW", f"Kênh DC1 – DR {show(channel)} Gbps thấp hơn nhu cầu {show(need / 1000)} Gbps.", "chosen.replication_gbps")
        replication = {"data_gb": copied, "mbps": number(need), "gbps": number(channel)}
        step("replication", "Băng thông nhân bản DC1 – DR", "dữ liệu × tỷ lệ thay đổi × 8 × 1000 ÷ 86400 × hệ số cao điểm", f"{show(copied)} × {show(a['change_pct_per_day'])}% × 8000 ÷ 86400 × {show(a['replication_peak'])}", need, "Mbps")
        links += [
            {"key": "dr_internet", "name": "DR · Internet trong nước", "plan": f"{isp} nhà mạng", "count": isp, "gbps": number(dr_internet), "note": "Dịch vụ chạy song song và khi chuyển đổi dự phòng"},
            {"key": "replication", "name": "Kênh DC1 – DR", "plan": "Kênh riêng, mã hóa IPsec", "count": 2, "gbps": number(channel), "note": "Nhân bản CSDL, kho tệp; tách khỏi Internet"},
        ]

    # 3. Firewalls
    firewalls = []

    def firewall(site: str, layer: str, need: Fraction, forced: str | None, note: str) -> None:
        found = pick_firewall(need)
        model, vspu = (forced, False) if forced else found or ("VM32", True)
        spec = FIREWALLS[model]
        if forced:
            vspu = min(exact(spec["threat"][0]), exact(spec["ssl"][0])) < need
        able = min(exact(spec["threat"][vspu]), exact(spec["ssl"][vspu]))
        if able < need:
            warn("FIREWALL_LOW", f"{layer}: FortiGate-{model} kiểm tra được {show(able)} Gbps, thấp hơn nhu cầu {show(need)} Gbps. Cần chia tải nhiều cặp hoặc dùng tường lửa phần cứng.", "traffic")
        elif vspu:
            warn("FIREWALL_NEEDS_VSPU", f"{layer}: FortiGate-{model} chỉ đủ {show(need)} Gbps khi bật vSPU, nhà cung cấp cloud phải cấp card SR-IOV.", "traffic")
        firewalls.append(
            {"site": site, "layer": layer, "model": model, "count": 2, "vcpu": spec["vcpu"], "ram_gb": spec["ram_gb"], "disk_gb": FIREWALL_DISK_GB, "vspu": vspu, "need_gbps": number(need), "able_gbps": number(able), "note": note}
        )

    years = int(a["warranty_years"])
    inner = demand * a["internal_fw_factor"]
    dc_codes = [i["code"] for i in items if i["site"] == "dc"]
    scope = f"{dc_codes[0]}–{dc_codes[-1]}" if len(dc_codes) > 1 else dc_codes[0]
    firewall("dc", f"{prefix}NGFW lớp biên", demand, chosen.firewall_dc, f"HA Active/Passive; gói UTP {years} năm")
    firewall("dc", f"{prefix}NGFW lớp nội bộ", inner, chosen.firewall_dc, f"HA Active/Passive; VDOM cho {scope}; {'IPsec tới DR; ' if has_dr else ''}gói UTP {years} năm")
    if has_dr:
        firewall("dr", "DR · NGFW (1 lớp, VDOM)", dr_demand, chosen.firewall_dr, f"HA Active/Passive; gói UTP {years} năm")

    # 4. WAF and DDoS
    domains = chosen.domains or int(round_up(len(dc_codes) * a["domains_per_item"]))
    waf = exact(chosen.waf_gbps) if chosen.waf_gbps else round_up(demand)
    rps = chosen.waf_rps or int(ceil(round_up(requests * a["traffic_growth"])))
    if chosen.waf_gbps and waf < demand:
        warn("WAF_LOW", f"WAF {show(waf)} Gbps thấp hơn tải có dự phòng {show(demand)} Gbps.", "chosen.waf_gbps")
    protection = {
        "waf_gbps": number(waf),
        "waf_rps": rps,
        "tls_per_second": ceil(Fraction(rps, 2)),
        "domains": domains,
        "ddos_gbps": number(internet * 10),
        "clean_gbps": number(internet),
        "dr_waf_gbps": number(waf * a["dr_load_ratio"]) if has_dr else 0,
        "dr_waf_rps": ceil(rps * a["dr_load_ratio"]) if has_dr else 0,
        "dr_tls_per_second": ceil(Fraction(rps, 2) * a["dr_load_ratio"]) if has_dr else 0,
        "dr_clean_gbps": number(dr_internet),
        "requests": number(requests),
    }
    step("waf_rps", "Yêu cầu HTTP mỗi giây qua WAF", "yêu cầu các nhóm × dự phòng, làm tròn lên số chẵn", f"{show(requests)} × {show(a['traffic_growth'])}", rps, "RPS")

    # 5. Protection services
    admins, pcs = int(a["admins"]), int(a["admin_pcs"])
    targets = tens_up(dc_vms * a["target_margin"])
    databases = [m for m in dc if m["vcpu"] and m["database"]]
    sensitive: dict[str, dict[str, Any]] = {}
    for m in dc:
        if m["vcpu"] and (m["database"] or m["zone"] in ("db", "sto")):
            label = "CSDL" if m["database"] else "Kho dữ liệu, ETL, chỉ mục" if m["zone"] == "db" else "Lưu trữ tệp, bản sao, sao lưu"
            entry = sensitive.setdefault(label, {"label": label, "count": 0, "codes": []})
            entry["count"] += 1
            code = next(i["code"] for i in items if any(x is m for x in i["machines"]))
            if code not in entry["codes"]:
                entry["codes"].append(code)
    dlp = tens_up((sum(s["count"] for s in sensitive.values()) + pcs) * (1 + a["dlp_spare_pct"] / 100))
    services = {
        "machines": dc_vms,
        "dr_machines": dr_vms,
        "targets": targets,
        "monitored": tens_up((dc_vms + dr_vms) * a["target_margin"]),
        "eps": chosen.eps or int(ceil(round_up(dc_vms * a["eps_per_machine"]))),
        "admins": admins,
        "admin_pcs": pcs,
        "endpoints": dc_vms + pcs,
        "databases": len(databases),
        "database_names": sorted({m["group"] for m in databases}),
        "k8s_nodes": sum(m["k8s"] and m["vcpu"] > 0 for m in dc),
        "sensitive": list(sensitive.values()),
        "dlp_licenses": dlp,
    }
    step("dlp", "License DLP", "làm tròn lên hàng chục ((máy nhạy cảm + máy quản trị) × (1 + dự phòng))", f"({sum(s['count'] for s in sensitive.values())} + {pcs}) × {show(1 + a['dlp_spare_pct'] / 100)}", dlp, "license")

    # 6. Backup: items without their own store get one, then everything is copied to another place
    own, missing = [], []
    for item in items:
        if item["site"] != "dc":
            continue
        store = sum(m["data_gb"] for m in item["machines"] if m["backup"])
        held = sum(m["data_gb"] for m in item["machines"])
        item["backup_gb"] = store
        if store:
            own.append({"code": item["code"], "gb": store})
        elif held:
            missing.append({"code": item["code"], "gb": held})
    extra = math.floor(sum(m["gb"] for m in missing) * a["backup_factor"] / 100 + Fraction(1, 2)) * 100
    offsite = sum(o["gb"] for o in own) + extra if data.offsite_copy else 0
    if missing:
        step("backup_extra", "Kho sao lưu bổ sung", "dữ liệu các hạng mục chưa có kho × hệ số, làm tròn hàng trăm", f"{show(sum(m['gb'] for m in missing))} × {show(a['backup_factor'])}", extra, "GB")
        warn("BACKUP_ADDED", f"{', '.join(m['code'] for m in missing)} chưa có kho sao lưu trong danh sách máy. Tool đã thêm kho {show(extra)} GB.", "items")
    if data.offsite_copy:
        step("offsite", "Bản sao cách biệt", "kho sao lưu các hạng mục + kho bổ sung", f"{show(sum(o['gb'] for o in own))} + {show(extra)}", offsite, "GB")
    else:
        warn("NO_OFFSITE", "Hồ sơ không có bản sao cách biệt. Mất trung tâm dữ liệu là mất cả bản sao lưu.", "offsite_copy")
    backup = {"own": own, "missing": missing, "extra_gb": extra, "offsite_gb": offsite}

    # 7. Totals as the summary sheet adds them
    def fw_totals(site: str) -> dict[str, int]:
        rows = [f for f in firewalls if f["site"] == site]
        disk = sum(f["count"] * f["disk_gb"] for f in rows)
        return add({"machines": sum(f["count"] for f in rows), "vcpu": sum(f["count"] * f["vcpu"] for f in rows), "ram_gb": sum(f["count"] * f["ram_gb"] for f in rows), "ssd_gb": disk, "storage_gb": disk})

    def store(gb: int) -> dict[str, int]:
        return {"s3_gb": gb, "storage_gb": gb}

    apps = {s: add(*(i["totals"] for i in items if i["site"] == s)) for s in ("dc", "dr")}
    dc_total = add(apps["dc"], fw_totals("dc"), store(extra + (0 if has_dr else offsite)))
    dr_total = add(apps["dr"], fw_totals("dr"), store(offsite if has_dr else 0))
    return {
        "traffic": traffic,
        "peak_gbps": number(peak),
        "demand_gbps": number(demand),
        "dr_demand_gbps": number(dr_demand),
        "links": links,
        "replication": replication,
        "firewalls": firewalls,
        "protection": protection,
        "services": services,
        "backup": backup,
        "apps": apps,
        "firewall_totals": {"dc": fw_totals("dc"), "dr": fw_totals("dr")},
        "dc_total": dc_total,
        "dr_total": dr_total,
        "total": add(dc_total, dr_total),
        "storage_names": STORAGES,
    }
