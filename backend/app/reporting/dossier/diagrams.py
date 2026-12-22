"""Drawings of a dossier: security zones, one work item, and the on-premises hardware with its cabling."""

from __future__ import annotations

from typing import Any

from app.modules.dossier.v1_0_0 import show
from app.reporting.dossier.scene import Box, Scene

ZONE_STYLE = {
    # zone: (title, frame colour, fill)
    "dmz": ("VÙNG DMZ", "#C0504D", "#FDECEC"),
    "app": ("VÙNG MÁY CHỦ ỨNG DỤNG", "#4472C4", "#E8F0FC"),
    "db": ("VÙNG CƠ SỞ DỮ LIỆU", "#548235", "#EAF5E3"),
    "sto": ("VÙNG LƯU TRỮ, SAO LƯU", "#A6915C", "#F4EFE3"),
    "ai": ("VÙNG AI", "#BF9000", "#FFF4DC"),
    "mgmt": ("VÙNG QUẢN TRỊ", "#7030A0", "#F3EAF8"),
}
NAVY, PURPLE = "#1F3864", "#7030A0"
CABLES = {
    # kind: (colour, dashed, legend)
    "smf": ("#C99700", False, "Cáp quang đơn mode OS2, đầu LC"),
    "mmf": ("#0097A7", False, "Cáp quang đa mode OM4, Ethernet"),
    "copper": ("#37474F", False, "Cáp đồng DAC, Ethernet 10G đến 100G"),
    "fc": ("#E65100", False, "Cáp quang đa mode OM4, Fibre Channel 32G"),
    "mgmt": ("#2E7D32", True, "Cáp đồng Cat6, mạng quản trị 1G"),
}


def _spec(t: dict[str, int], zone: str) -> list[str]:
    lines = [f"{show(t['machines'])} máy · {show(t['vcpu'])} vCPU · {show(t['ram_gb'])} GB"] if t["machines"] else []
    if zone == "sto":
        lines.append(f"{show(t['storage'])} GB")
    if t["gpu"]:
        lines.append(f"{t['gpu']} GPU")
    return lines


def _sum(machines: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "machines": sum(m["vcpu"] > 0 for m in machines),
        "vcpu": sum(m["vcpu"] for m in machines),
        "ram_gb": sum(m["ram_gb"] for m in machines),
        "gpu": sum(bool(m["gpu"]) for m in machines),
        "storage": sum(m["os_gb"] + m["data_gb"] for m in machines),
    }


def _cards(items: list[dict[str, Any]], zone: str) -> list[tuple[str, list[str]]]:
    """One card per work item; a site with a single item shows its server groups instead."""
    cards = []
    for item in items:
        machines = [m for m in item["machines"] if m["zone"] == zone]
        if not machines:
            continue
        if len(items) > 1:
            cards.append((f"{item['code']} · {item['name']}", _spec(_sum(machines), zone)))
            continue
        groups: dict[str, list[dict[str, Any]]] = {}
        for m in machines:
            groups.setdefault(m["group"].rstrip("0123456789 ") or m["group"], []).append(m)
        cards += [(name, _spec(_sum(g), zone)) for name, g in groups.items()]
    return cards


def _zone(scene: Scene, zone: str, cards: list[tuple[str, list[str]]], x: float, y: float, w: float, card_w: float = 280) -> Box:
    title, stroke, fill = ZONE_STYLE[zone]
    per_row = max(1, int((w - 24) // (card_w + 16)))
    rows = -(-len(cards) // per_row)
    frame = scene.box(x, y, w, 56 + rows * 106, title, stroke=stroke, fill=fill, title_color=stroke, corner_title=True, weight=2.4, size=17)
    for index, (name, lines) in enumerate(cards):
        row, col = divmod(index, per_row)
        count = min(per_row, len(cards) - row * per_row)
        left = x + (w - count * card_w - (count - 1) * 16) / 2
        scene.box(left + col * (card_w + 16), y + 46 + row * 106, card_w, 92, name, lines, stroke=stroke)
    return frame


def _down(scene: Scene, a: Box, b: Box, label: str = "") -> None:
    middle = (a.bottom + b.y) / 2
    points = [(a.cx, a.bottom), (b.cx, b.y)] if abs(a.cx - b.cx) < 2 else [(a.cx, a.bottom), (a.cx, middle), (b.cx, middle), (b.cx, b.y)]
    scene.line(*points, label=label, label_at=((a.cx + b.cx) / 2, middle) if label else None)


def _firewall_text(f: dict[str, Any], mode: str) -> tuple[str, list[str]]:
    layer = f["layer"].split("· ")[-1]
    if mode == "cloud":
        return f"{layer} · FortiGate-{f['model']} × {f['count']} (HA)", [f"Kiểm tra được {show(f['able_gbps'])} Gbps, cần {show(round(f['need_gbps'], 1))} Gbps"]
    return f"{layer} · thiết bị phần cứng × {f['count']} (HA)", [f"Tải cần kiểm tra {show(round(f['need_gbps'], 1))} Gbps"]


def _column(scene: Scene, result: dict[str, Any], site: str, mode: str, x: float, y: float, w: float) -> tuple[float, Box]:
    """Draw one site top down; return its bottom and the inner firewall, where management attaches."""
    cloud = result["cloud"]
    items = [i for i in result["items"] if i["site"] == site]
    links = {li["key"]: li for li in cloud["links"]}
    protection = cloud["protection"]
    dc = site == "dc"
    net = links["internet"] if dc else links["dr_internet"]
    sources = [("Internet", f"{net['count']} nhà mạng × {show(net['gbps'])} Gbps")]
    if dc and "private" in links:
        sources.append(("Mạng TSLCD", f"{links['private']['count']} × {show(links['private']['gbps'])} Gbps"))
    if dc:
        sources.append(("Quản trị từ xa", "VPN 100 Mbps, xác thực 2 yếu tố"))
    gap = 24
    each = (w - gap * (len(sources) - 1)) / len(sources)
    tops = [scene.box(x + i * (each + gap), y, each, 60, name, [text]) for i, (name, text) in enumerate(sources)]
    y += 96
    ddos_lines = [f"Hấp thụ ≥ {show(protection['ddos_gbps'])} Gbps · lưu lượng sạch {show(protection['clean_gbps'])} Gbps · luôn bật"] if dc else [f"Lưu lượng sạch {show(protection['dr_clean_gbps'])} Gbps"]
    name = f"Chống DDoS ({'nhà mạng / NCC cloud' if mode == 'cloud' else 'thuê nhà mạng'})" if "ddos" in result["solutions"] else "Kênh Internet, mạng chuyên dùng"
    last = scene.box(x, y, w, 58, name, ddos_lines if "ddos" in result["solutions"] else [], fill="#F2F2F2", stroke="#7F7F7F")
    for top in tops:
        scene.line((top.cx, top.bottom), (top.cx, last.y))
    inner_w = min(w, 760)
    left = x + (w - inner_w) / 2
    prefix = "" if dc else "dr_"
    if "waf" in result["solutions"]:
        waf = scene.box(left, last.bottom + 34, inner_w, 58, f"WAF, cân bằng tải ({'dịch vụ NCC cloud' if mode == 'cloud' else 'cặp thiết bị'}, HA)", [f"{show(protection[prefix + 'waf_gbps'])} Gbps HTTPS · {show(protection[prefix + 'waf_rps'])} yêu cầu/giây · {protection['domains']} ứng dụng"], fill="#FDE5D8", stroke="#C55A11", weight=2)
        _down(scene, last, waf)
        last = waf
    fws = [f for f in cloud["firewalls"] if f["site"] == site]
    zones = {z: _cards(items, z) for z in ZONE_STYLE}

    def firewall(f: dict[str, Any], above: Box) -> Box:
        title, lines = _firewall_text(f, mode)
        box = scene.box(left, above.bottom + 34, inner_w, 58, title, lines, fill="#DAE8FC", stroke="#2F5597", weight=2.4)
        _down(scene, above, box)
        return box

    last = inner = firewall(fws[0], last)
    if zones["dmz"]:
        frame = _zone(scene, "dmz", zones["dmz"], x, last.bottom + 34, w)
        _down(scene, last, frame)
        last = frame
    if len(fws) > 1:
        last = inner = firewall(fws[1], last)
    for zone in ("app", "db"):
        if zones[zone]:
            frame = _zone(scene, zone, zones[zone], x, last.bottom + 34, w)
            _down(scene, last, frame)
            last = frame
    backup = cloud["backup"]
    has_dr = result["layout"] == "sites"
    if dc and backup["extra_gb"]:
        zones["sto"].append(("Kho sao lưu bổ sung", [", ".join(m["code"] for m in backup["missing"]), f"{show(backup['extra_gb'])} GB"]))
    if backup["offsite_gb"] and (not dc or not has_dr):
        zones["sto"].append(("Bản sao cách biệt" + ("" if has_dr else ", đặt nơi khác"), [f"{show(backup['offsite_gb'])} GB, không sửa xoá được"]))
    rest = [z for z in ("sto", "ai", "mgmt") if zones[z]]
    bottom = last.bottom
    wide = [rest] if rest and len(rest) * 340 <= w else [[z] for z in rest]
    for row in wide:
        part = (w - 24 * (len(row) - 1)) / len(row)
        top = bottom + 40
        for i, zone in enumerate(row):
            frame = _zone(scene, zone, zones[zone], x + i * (part + 24), top, part)
            if row is wide[0]:
                _down(scene, last, frame)
            bottom = max(bottom, frame.bottom)
    return bottom, inner


def _services(scene: Scene, result: dict[str, Any], x: float, y: float) -> Box:
    s = result["cloud"]["services"]
    chosen = result["solutions"]
    every = [
        ("siem", "SIEM", f"{s['targets']} nguồn log · {show(s['eps'])} EPS · lưu 3 tháng"),
        ("pam", "PAM", f"{s['admins']} quản trị viên · {s['targets']} máy đích"),
        ("edr", "Antivirus/EDR", f"{s['machines']} máy chủ · {s['admin_pcs']} máy quản trị"),
        ("dbf", "Tường lửa CSDL", f"{s['databases']} máy chủ CSDL"),
        ("dlp", "DLP", f"{s['dlp_licenses']} license"),
        ("", "Sao lưu tập trung", f"{s['machines']} máy ảo · {s['databases']} CSDL"),
        ("scan", "Rà quét lỗ hổng", f"{s['targets']} IP · {result['cloud']['protection']['domains']} ứng dụng web"),
        ("patch", "Quản lý bản vá", "kho bản vá nội bộ"),
        ("nms", "Giám sát hạ tầng (NMS)", f"{s['monitored']} đối tượng"),
        ("", "NTP, xác thực 2 yếu tố", "đồng bộ thời gian, OTP quản trị"),
    ]
    cards = [(name, text) for key, name, text in every if not key or key in chosen]
    frame = scene.box(x, y, 360, 60 + len(cards) * 74, "VÙNG QUẢN TRỊ, ATTT", stroke=PURPLE, fill="#F3EAF8", title_color=PURPLE, corner_title=True, weight=2.4, size=17)
    for i, (name, text) in enumerate(cards):
        scene.box(x + 18, y + 48 + i * 74, 324, 62, name, [text], stroke=PURPLE)
    return frame


def zones_scene(result: dict[str, Any], title: str, mode: str) -> Scene:
    """Traffic path through the security zones, one column per site."""
    scene = Scene("Mô hình phân vùng")
    cloud = result["cloud"]
    apps = {k: cloud["apps"]["dc"][k] + cloud["apps"]["dr"][k] for k in ("machines", "vcpu", "ram_gb", "gpu")}
    scene.text(50, 36, f"Mô hình phân vùng {'hạ tầng cloud' if mode == 'cloud' else 'hạ tầng on-prem'}", 25, True, NAVY)
    scene.text(50, 78, f"{title}: {show(apps['machines'])} máy · {show(apps['vcpu'])} vCPU · {show(apps['ram_gb'])} GB RAM" + (f" · {apps['gpu']} GPU" if apps["gpu"] else ""), 14)
    two = result["layout"] == "sites"
    y = 118
    w = 1000 if two else 1300
    if two:
        scene.text(50, y, "DC1 · TRUNG TÂM DỮ LIỆU CHÍNH", 19, True, NAVY)
        scene.text(50 + w + 480, y, "DR · TRUNG TÂM DỮ LIỆU DỰ PHÒNG", 19, True, NAVY)
        y += 42
    bottom, inner = _column(scene, result, "dc", mode, 50, y, w)
    panel = _services(scene, result, 50 + w + 60, y + 350)
    scene.line((inner.right, inner.cy), (panel.x - 24, inner.cy), (panel.x - 24, panel.y + 24), (panel.x, panel.y + 24), dashed=True, label="quản trị, log", label_at=((inner.right + panel.x) / 2, inner.cy))
    if two:
        other, _ = _column(scene, result, "dr", mode, 50 + w + 480, y, w)
        bottom = max(bottom, other)
        link = next(li for li in cloud["links"] if li["key"] == "replication")
        channel = scene.box(panel.x, y + 238, panel.w, 84, "Kênh DC1 – DR", [f"{link['count']} × {show(link['gbps'])} Gbps, mã hóa IPsec", "Nhân bản CSDL, kho tệp"], stroke=NAVY, dashed=True, weight=2)
        edge = (w - 760) / 2
        scene.line((50 + w - edge, channel.cy), (channel.x, channel.cy), dashed=True, color=NAVY)
        scene.line((channel.right, channel.cy), (50 + w + 480 + edge, channel.cy), dashed=True, color=NAVY)
    note = "Dịch vụ ATTT, WAF, chống DDoS do nhà cung cấp cloud đề xuất hãng. Tường lửa ghi model tham chiếu." if mode == "cloud" else "Chưa chọn hãng. Dịch vụ ATTT chạy trên cụm ảo hoá của đơn vị; chống DDoS dung lượng lớn thuê nhà mạng."
    scene.text(50, max(bottom, panel.bottom) + 34, note, 14, color="#4A5561")
    return scene


def item_scene(item: dict[str, Any]) -> Scene:
    """Zones of one work item, one card per server group."""
    scene = Scene(item["code"])
    scene.text(40, 30, f"{item['code']} · {item['name']}", 21, True, NAVY)
    t = item["totals"]
    scene.text(40, 66, f"{t['machines']} máy · {show(t['vcpu'])} vCPU · {show(t['ram_gb'])} GB RAM · {show(t['storage_gb'])} GB lưu trữ", 14)
    y, last = 104.0, None
    for zone in ZONE_STYLE:
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for m in item["machines"]:
            if m["zone"] == zone:
                groups.setdefault((m["group"], m["vcpu"], m["ram_gb"], m["os_gb"], m["data_gb"], m["storage"]), []).append(m)
        if not groups:
            continue
        cards = []
        for (name, vcpu, ram, os_gb, data, _), ms in groups.items():
            codes = ms[0]["code"] if len(ms) == 1 else f"{ms[0]['code']} đến {ms[-1]['code'].split('-')[-1]}"
            lines = [f"{vcpu} vCPU · {show(ram)} GB" + (" · GPU" if ms[0]["gpu"] else "")] if vcpu else []
            cards.append((f"{codes} · {name}", [*lines, f"OS {show(os_gb)} · Data {show(data)} GB" if vcpu else f"{show(data)} GB"]))
        frame = _zone(scene, zone, cards, 40, y, 960)
        if last:
            _down(scene, last, frame)
        last, y = frame, frame.bottom + 34
    return scene


def hardware_scene(site: dict[str, Any]) -> Scene:
    """Devices of one on-premises site, with cable type, speed and count on every line and a legend."""
    scene = Scene(f"Đấu nối {site['name']}")
    scene.text(50, 34, f"Mô hình thiết bị và đấu nối {site['name']}", 25, True, NAVY)
    scene.text(50, 76, f"{site['servers']} server · {site['racks']} tủ rack · {show(site['power_kw'])} kW. Chưa chọn hãng.", 14)
    by_pair: dict[tuple[str, str], dict[str, Any]] = {(li["from"], li["to"]): li for li in site["links"]}

    def pair(x: float, y: float, w: float, title: str, names: list[str], fill: str, stroke: str, line: str = "") -> Box:
        frame = scene.box(x, y, w, 116, title, fill="#FFFFFF", stroke=stroke, dashed=True, corner_title=True, title_color=stroke, size=14)
        each = (w - 16 * (len(names) + 1)) / len(names)
        for i, name in enumerate(names):
            scene.box(x + 16 + i * (each + 16), y + 40, each, 62, name, [line] if line else [], fill=fill, stroke=stroke, size=14)
        return frame

    def cable(points: list[tuple[float, float]], link: dict[str, Any] | None, at: tuple[float, float], text: str = "") -> None:
        if link:
            color, dashed, _ = CABLES[link["kind"]]
            scene.line(*points, color=color, dashed=dashed, arrow=False, weight=2.6, label=text or f"{show(link['count'])} × {link['speed']}", label_at=at)

    core = "Switch leaf" if site["spines"] else "Switch lõi DC"
    mid = 800.0
    isps = [li for li in site["links"] if li["to"] == "Switch WAN"]
    each = min(300.0, (1200 - 20 * (len(isps) - 1)) / max(1, len(isps)))
    left = mid - (len(isps) * each + (len(isps) - 1) * 20) / 2
    wan = pair(mid - 230, 270, 460, "Lớp WAN", ["Switch WAN 1", "Switch WAN 2"], "#F2F2F2", "#5F6B76")
    for i, li in enumerate(isps):
        cloud = scene.box(left + i * (each + 20), 118, each, 60, li["from"].replace("Nhà mạng: ", ""), [f"{li['count']} × {li['speed']}"], fill="#FFF8E1", stroke="#C99700")
        cable([(cloud.cx, cloud.bottom), (cloud.cx, 224), (mid, 224), (mid, wan.y)], li, (cloud.cx, 201))
    layers = site["firewalls"] // 2
    edge = pair(mid - 230, 440, 460, "Tường lửa lớp biên (HA)" if layers > 1 else "Tường lửa (HA)", ["Tường lửa 1", "Tường lửa 2"], "#DAE8FC", "#2F5597")
    cable([(mid, wan.bottom), (mid, edge.y)], by_pair.get(("Switch WAN", "Tường lửa")), (mid, (wan.bottom + edge.y) / 2))
    waf = pair(60, 440, 400, "WAF, cân bằng tải (HA)", ["WAF 1", "WAF 2"], "#FDE5D8", "#C55A11") if site["adc"] else None
    inner = pair(1140, 440, 400, "Tường lửa nội bộ (HA)", ["Tường lửa 3", "Tường lửa 4"], "#DAE8FC", "#2F5597") if layers > 1 else None
    names = [f"Leaf {i + 1}" for i in range(site["leaves"])] if site["spines"] else ["Switch lõi 1", "Switch lõi 2"]
    if len(names) > 8:
        names = [*names[:7], f"Leaf 8 đến {len(names)}"]
    leaf_w = 1000 if site["spines"] else 700
    leaf = pair(mid - leaf_w / 2, 650, leaf_w, f"{core}: {site['leaves']} bộ, chạy theo cặp MLAG", names, "#E3F2FD", "#1565C0")
    fw_link, waf_link = by_pair.get(("Tường lửa", core)), by_pair.get(("WAF, cân bằng tải", core))
    half = dict(fw_link, count=fw_link["count"] // layers) if fw_link else None
    cable([(mid, edge.bottom), (mid, leaf.y)], half, (mid, 602))
    if waf:
        cable([(waf.cx, waf.bottom), (waf.cx, 602), (leaf.x + 60, 602), (leaf.x + 60, leaf.y)], waf_link, ((waf.cx + leaf.x + 60) / 2, 602) if leaf.x > waf.cx else (waf.cx, 580))
    if inner:
        cable([(inner.cx, inner.bottom), (inner.cx, 602), (leaf.right - 60, 602), (leaf.right - 60, leaf.y)], half, ((inner.cx + leaf.right - 60) / 2, 602) if leaf.right < inner.cx else (inner.cx, 580))
    old = by_pair.get((core, "Mạng hiện có"))
    if old:
        box = scene.box(40, 676, 150, 64, "Mạng hiện có", fill="#F2F2F2", stroke="#5F6B76", size=14)
        cable([(box.right, box.cy), (leaf.x, box.cy)], old, ((box.right + leaf.x) / 2, box.cy - 14))
    if site["spines"]:
        spine = pair(1400, 650, 300, f"Spine: {site['spines']} bộ", [f"Spine {i + 1}" for i in range(site["spines"])] if site["spines"] < 3 else [f"Spine 1 đến {site['spines']}"], "#E0F7FA", "#00838F")
        cable([(leaf.right, leaf.cy + 14), (spine.x, spine.cy + 14)], by_pair.get(("Switch leaf", "Switch spine")), ((leaf.right + spine.x) / 2, leaf.cy))

    # Servers hang from one Ethernet bus and share one Fibre Channel bus
    groups = [
        ("Server ảo hoá", site["hosts"], [f"{site['vms'] - site['gpu_vms'] + site['extra_vms']} máy ảo"], True),
        ("Server GPU", site["gpu_hosts"], [f"{site['gpu_vms']} máy ảo AI"], True),
        ("Node lưu trữ đối tượng", site["object_nodes"], [f"{site['object_disks']} ổ HDD"], False),
        ("Server sao lưu", site["backup_servers"], [f"{site['backup_disks']} ổ HDD"], True),
    ]
    groups = [g for g in groups if g[1]]
    top, bus = 890.0, 836.0
    wide = min(330.0, (1400 - 24 * (len(groups) - 1)) / len(groups))
    start = mid - (len(groups) * wide + (len(groups) - 1) * 24) / 2
    server_link = by_pair.get(("Server, node lưu trữ, sao lưu", core))
    fc_link = by_pair.get(("Server, sao lưu", "Switch SAN"))
    boxes = []
    for i, (name, count, lines, has_fc) in enumerate(groups):
        box = scene.box(start + i * (wide + 24), top, wide, 84, f"{name} × {count}", lines, fill="#E8F5E9", stroke="#2E7D32", weight=2)
        boxes.append((box, has_fc))
    ether = CABLES["copper"][0]
    scene.line((min(b.cx for b, _ in boxes), bus), (max([b.cx for b, _ in boxes] + [mid]), bus), color=ether, arrow=False, weight=2.6)
    for box, _ in boxes:
        scene.line((box.cx, bus), (box.cx, box.y), color=ether, arrow=False, weight=2.6)
    cable([(mid, leaf.bottom), (mid, bus)], server_link, (mid, (leaf.bottom + bus) / 2))
    bottom = top + 84
    if fc_link:
        orange = CABLES["fc"][0]
        fc_bus = 1016.0
        attached = [b for b, has_fc in boxes if has_fc]
        scene.line((min(b.cx for b in attached), fc_bus), (max([b.cx for b in attached] + [mid]), fc_bus), color=orange, arrow=False, weight=2.6)
        for box in attached:
            scene.line((box.cx, box.bottom), (box.cx, fc_bus), color=orange, arrow=False, weight=2.6)
        san = pair(mid - 280, 1070, 560, "Hai fabric SAN tách rời", ["Switch SAN A", "Switch SAN B"], "#FFF3E0", orange)
        cable([(mid, fc_bus), (mid, san.y)], fc_link, (mid, fc_bus + 27))
        storage = scene.box(mid - 230, 1244, 460, 84, f"Storage SAN × {site['arrays']}", [f"SSD dùng được {show(round(site['ssd_usable_tb'], 1))} TB" + (f" · HDD {show(round(site['hdd_usable_tb'], 1))} TB" if site["hdd_tb"] else "")], fill="#FFF3E0", stroke=orange, weight=2)
        cable([(mid, san.bottom), (mid, storage.y)], by_pair.get(("Storage", "Switch SAN")), (mid, (san.bottom + storage.y) / 2))
        bottom = storage.bottom
    elif site["arrays"]:
        storage = scene.box(mid - 230, 1040, 460, 84, f"Storage × {site['arrays']}", [f"SSD {site['ssd_disks']} ổ · HDD {site['hdd_disks']} ổ"], fill="#FFF3E0", stroke="#E65100", weight=2)
        side = start - 40
        cable([(mid, bus), (side, bus), (side, storage.cy), (storage.x, storage.cy)], by_pair.get(("Storage", core)), (side + 70, 1010))
        bottom = storage.bottom

    # Management network
    green = CABLES["mgmt"][0]
    oob = scene.box(1770, 500, 210, 110, f"Switch quản trị × {site['oob']}", ["Mạng riêng, tách khỏi", "mạng dữ liệu"], fill="#E8F5E9", stroke=green, weight=2, size=14)
    link = by_pair.get(("Cổng quản trị mọi thiết bị", "Switch quản trị"))
    right = max(b.right for b, _ in boxes)
    cable([(right, top + 42), (oob.cx, top + 42), (oob.cx, oob.bottom)], link, ((right + oob.cx) / 2, top + 42), f"{show(link['count'])} × 1 Gbps, từ mọi thiết bị")

    # Legend
    y = bottom + 46
    kinds = [k for k in CABLES if any(li["kind"] == k for li in site["links"])]
    scene.box(50, y, 1930, 44 + 30 * -(-len(kinds) // 2), "CHÚ THÍCH: số trên đường nối là số sợi × tốc độ mỗi sợi", stroke="#9AA5B1", corner_title=True, size=14)
    for i, kind in enumerate(kinds):
        color, dashed, text = CABLES[kind]
        x, row = 76 + (i % 2) * 940, y + 54 + (i // 2) * 30
        scene.line((x, row), (x + 70, row), color=color, dashed=dashed, arrow=False, weight=3)
        scene.text(x + 86, row - 11, text, 14)
    return scene


def scenes(result: dict[str, Any], title: str, mode: str) -> dict[str, Scene]:
    """Every drawing of one offer, by the key used in download links."""
    out = {"zones": zones_scene(result, title, mode)}
    if mode == "onprem":
        out |= {f"hardware_{site['site']}": hardware_scene(site) for site in result["onprem"]}
    else:
        out |= {f"item_{n}": item_scene(item) for n, item in enumerate(result["items"], 1)}
    return out
