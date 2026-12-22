"""On-premises side of the dossier: the same machine list turned into hardware, cabling and a full parts list.

RELEASED: do not edit. Copy the package to a new version instead.
Sizes use 1 TB = 1000 GB. No vendor is chosen: every row states the minimum the offer must meet.
"""

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction
from typing import Any

from app.core.engine import ceil, exact, number
from app.modules.dossier.v1_0_0.cloud import round_up
from app.modules.dossier.v1_0_0.inputs import Dossier

HYPERVISOR_CORES, HYPERVISOR_RAM_GB = 2, 32
VM_RAM_OVERHEAD = Fraction(101, 100)
MIN_CLUSTER = {"fc": 3, "ip": 3, "hci": 4}
HCI_COPIES = 2
SERVER_DISK_BAYS = 24
OBJECT_DISK_BAYS, OBJECT_MIN_NODES = 12, 4
RACK_UNITS = 34  # of 42U: the rest is for patch panels, cable managers and air flow
UPS_STEPS = [Fraction(n) for n in (6, 10, 20, 30, 40, 60, 80, 100, 120, 160, 200, 300, 400, 500)]
OPTIC = {1: "SFP 1G", 10: "SFP+ 10G", 25: "SFP28 25G", 40: "QSFP+ 40G", 100: "QSFP28 100G", 400: "QSFP-DD 400G"}

# Protection tools a cloud provider runs for you and an on-premises site has to host itself.
SECURITY_MACHINES: list[tuple[str, str, int, int, int, int, int]] = [
    # solution it belongs to, name, count, vCPU, RAM GB, OS GB, data GB
    ("siem", "SIEM, lưu log", 3, 16, 64, 100, 0),  # data comes from the event rate
    ("pam", "PAM, xác thực 2 yếu tố", 2, 8, 16, 100, 500),
    ("edr", "Quản lý AV/EDR", 2, 8, 16, 100, 300),
    ("nms", "Giám sát hạ tầng (NMS)", 1, 8, 32, 100, 500),
    ("patch", "Kho bản vá, container image", 1, 4, 16, 100, 2000),
    ("dlp", "Quản lý DLP, tường lửa CSDL", 2, 8, 16, 100, 500),
    ("scan", "Rà quét lỗ hổng", 1, 8, 16, 100, 200),
    ("", "NTP, DNS nội bộ", 2, 2, 4, 100, 0),
]
LOG_BYTES, LOG_DAYS, LOG_COPIES = 500, 90, 2

Warn = Callable[..., None]


def optic(gbps: Fraction) -> tuple[int, str]:
    speed = next((s for s in OPTIC if s >= gbps), 400)
    return speed, OPTIC[speed]


class Parts:
    """Collects the parts list of one site."""

    def __init__(self, spare_pct: Fraction, show: Callable[[Any], str]) -> None:
        self.rows: list[dict[str, Any]] = []
        self.section = ""
        self.spare_pct = spare_pct
        self.show = show

    def add(self, name: str, spec: str, qty: int | Fraction, unit: str, reason: str) -> None:
        if qty > 0:
            self.rows.append({"section": self.section, "name": name, "spec": spec, "qty": ceil(Fraction(qty)), "unit": unit, "reason": reason})

    def add_spare(self, name: str, spec: str, used: int, unit: str, reason: str) -> None:
        """Small parts get spares, at least two, because a missing cable stops an installation."""
        if used:
            spare = max(2, ceil(used * self.spare_pct / 100))
            self.add(name, spec, used + spare, unit, f"{reason}: {self.show(used)} dùng, {self.show(spare)} dự phòng")


def size_site(site: str, data: Dossier, a: dict[str, Fraction], cloud: dict[str, Any], items: list[dict[str, Any]], warn: Warn, show: Callable[[Any], str]) -> dict[str, Any]:
    dc = site == "dc"
    where = "DC1" if dc else "DR"
    label = f"{where}: " if cloud["dr_total"]["machines"] else ""
    machines = [m for i in items if i["site"] == site for m in i["machines"]]
    growth = 1 + a["growth_pct"] / 100
    years = int(a["warranty_years"])
    vms = [m for m in machines if m["vcpu"]]
    services = cloud["services"]
    chosen = set(data.active_solutions)

    # Machines the site has to run besides the applications
    extra = []
    if data.security_machines:
        events = services["eps"] * LOG_BYTES * 86_400 * LOG_DAYS * LOG_COPIES / Fraction(10**9)
        for solution, name, count, vcpu, ram, os_gb, disk in SECURITY_MACHINES if dc else SECURITY_MACHINES[-1:]:
            if solution and solution not in chosen:
                continue
            if solution == "siem":
                disk = ceil(events / count)
            extra.append({"name": name, "count": count, "vcpu": vcpu, "ram_gb": ram, "os_gb": os_gb, "data_gb": disk})
    extra_vcpu = sum(e["count"] * e["vcpu"] for e in extra)
    extra_ram = sum(e["count"] * e["ram_gb"] for e in extra)
    extra_disk = sum(e["count"] * (e["os_gb"] + e["data_gb"]) for e in extra)
    extra_count = sum(e["count"] for e in extra)

    # Hosts
    host_cores, host_ram = int(a["host_cores"]), int(a["host_ram_gb"])
    load = a["load_target_pct"] / 100
    cores_per_host = max(Fraction(1), (host_cores - HYPERVISOR_CORES) * load)
    ram_per_host = max(Fraction(1), (host_ram - HYPERVISOR_RAM_GB) * load)
    spare = int(a["spare_hosts"])

    def need(group: list[dict[str, Any]]) -> tuple[int, int, int]:
        dense = sum(m["vcpu"] for m in group if m["zone"] in ("db", "ai"))
        return sum(m["vcpu"] for m in group) - dense, dense, sum(m["ram_gb"] for m in group)

    plain, gpu_vms = [m for m in vms if not m["gpu"]], [m for m in vms if m["gpu"]]
    app_vcpu, db_vcpu, ram = need(plain)
    app_vcpu += extra_vcpu
    ram += extra_ram
    need_cores = (app_vcpu / a["app_vcpu_per_core"] + db_vcpu / a["db_vcpu_per_core"]) * growth
    need_ram = ram * VM_RAM_OVERHEAD * growth
    by_cpu, by_ram = ceil(need_cores / cores_per_host), ceil(need_ram / ram_per_host)
    working = max(by_cpu, by_ram)
    hosts = max(working + spare, MIN_CLUSTER[data.storage_design]) if working else 0
    if spare == 0:
        warn("NO_SPARE_HOST", f"{label}cụm ảo hoá không có server dự phòng.", "assumptions.spare_hosts")
    for m in vms:
        wide = host_cores * (a["gpu_vcpu_per_core"] if m["gpu"] else 1)
        if m["vcpu"] > wide or m["ram_gb"] * VM_RAM_OVERHEAD > host_ram - HYPERVISOR_RAM_GB:
            warn("VM_WIDER_THAN_HOST", f"{label}{m['name']} cần {show(m['vcpu'])} vCPU, {show(m['ram_gb'])} GB RAM, lớn hơn một server {host_cores} core, {show(host_ram)} GB. Tăng cấu hình server hoặc chia nhỏ máy.", "assumptions.host_ram_gb")
            break

    # GPU hosts: every GPU machine keeps its own cards
    gpu_vcpu = sum(m["vcpu"] for m in gpu_vms)
    gpu_ram = sum(m["ram_gb"] for m in gpu_vms)
    gpu_limits = [
        ceil(len(gpu_vms) / a["gpus_per_host"]),
        ceil(gpu_vcpu / a["gpu_vcpu_per_core"] / (host_cores - HYPERVISOR_CORES)),
        ceil(gpu_ram * VM_RAM_OVERHEAD / (host_ram - HYPERVISOR_RAM_GB)),
    ]
    gpu_hosts = max(gpu_limits)
    gpus: dict[str, int] = {}
    for m in gpu_vms:
        gpus[m["gpu"]] = gpus.get(m["gpu"], 0) + 1
    if gpu_hosts:
        warn("GPU_NO_SPARE", f"{label}{gpu_hosts} server GPU chưa tính server dự phòng vì chi phí lớn. Hỏng một server là giảm năng lực AI.", "items")

    # Storage. Data that lives in a backup store never shares the production array.
    kept = [m for m in machines if not m["backup"]]
    ssd_tb = (sum(m["os_gb"] for m in machines) + sum(m["data_gb"] for m in kept if m["storage"] == "block_ssd") + extra_disk) * growth / 1000
    hdd_tb = sum(m["data_gb"] for m in kept if m["storage"] == "block_hdd") * growth / 1000
    object_tb = sum(m["data_gb"] for m in kept if m["storage"] == "object") * growth / 1000
    backup_gb = sum(m["data_gb"] for m in machines if m["backup"])
    backup_gb += cloud["backup"]["extra_gb"] if dc else cloud["backup"]["offsite_gb"]
    backup_tb = backup_gb * growth / 1000
    fill, raid = a["fill_target_pct"] / 100, a["raid_pct"] / 100
    ssd, hdd = a["ssd_tb"], a["hdd_tb"]
    hci = data.storage_design == "hci"

    def disks(usable: Fraction, size: Fraction, least: int = 8) -> int:
        count = max(least, ceil(usable / raid / size))
        return count + ceil(Fraction(count, 24))

    ssd_usable, hdd_usable, object_usable, backup_usable = (tb / fill for tb in (ssd_tb, hdd_tb, object_tb, backup_tb))
    ssd_disks = per_host = 0
    if hci:
        raw = ssd_usable * HCI_COPIES
        hosts = max(hosts, ceil(raw / ssd / SERVER_DISK_BAYS) + 1) if hosts else 0
        per_host = max(4, ceil(raw / ssd / max(1, hosts - 1))) if hosts else 0
        ssd_disks = per_host * hosts
    elif ssd_tb:
        ssd_disks = disks(ssd_usable, ssd)
    arrays = 1 if (not hci and ssd_tb) or (hci and hdd_tb) else 0
    hdd_disks = disks(hdd_usable, hdd) if hdd_tb else 0
    object_raw = object_usable / (a["ec_pct"] / 100)
    object_nodes = max(OBJECT_MIN_NODES, ceil(object_raw / hdd / OBJECT_DISK_BAYS)) if object_tb else 0
    object_per_node = max(4, ceil(object_raw / hdd / object_nodes)) if object_nodes else 0
    backup_disks = disks(backup_usable, hdd) if backup_tb else 0
    backup_servers = ceil(Fraction(backup_disks, SERVER_DISK_BAYS)) if backup_disks else 0
    object_like = [m["group"] for m in kept if m["storage"] == "block_hdd" and m["vcpu"]]
    if len(object_like) > len(set(object_like)):
        warn("DOUBLE_PROTECTION", f"{label}Danh sách có nhóm nhiều máy lưu trữ dùng Block HDD. Nếu các máy này tự nhân bản dữ liệu cho nhau thì đặt trên RAID là dự phòng hai lớp, cần hỏi dung lượng đã ghi là thô hay dùng được.", "items")

    servers = hosts + gpu_hosts + object_nodes + backup_servers

    # Ethernet: leaf pairs, spines only when one pair is not enough
    ports, speed = int(a["server_ports"]), int(a["server_port_gbps"])
    firewalls = [f for f in cloud["firewalls"] if f["site"] == site]
    fw_count = sum(f["count"] for f in firewalls)
    adc = 2 if "waf" in chosen else 0
    array_ports = 0 if hci and not arrays else 8
    array_eth = arrays * array_ports if data.storage_design != "fc" else 0
    server_cables = servers * ports
    uplinks = int(a["uplinks"])
    outside = fw_count * 2 + adc * 2 + uplinks
    oob_base = servers + arrays * 2 + fw_count + adc
    oob = max(1, ceil(Fraction(oob_base + 12, 44)))
    leaf_ports = server_cables + array_eth + outside + oob * 2
    pairs = max(1, ceil(Fraction(leaf_ports, 2 * 44)))
    leaves = pairs * 2
    spines = 0 if pairs == 1 else 2 if leaves <= 32 else 4
    per_leaf = 0
    if spines:
        per_leaf = ceil(Fraction(ceil(Fraction(leaf_ports, leaves)) * speed, 3 * 100))
        per_leaf = ceil(Fraction(max(2, per_leaf), spines)) * spines
    fabric_links = leaves * per_leaf

    # Fibre Channel: two separate fabrics
    fc_ports = fc_switches = fc_size = 0
    if data.storage_design == "fc":
        fc_hosts = hosts + gpu_hosts + backup_servers
        array_ports = max(8, 2 * ceil(Fraction(fc_hosts, 10)))
        fc_ports = fc_hosts * 2 + arrays * array_ports
        per_fabric = ceil(Fraction(fc_ports, 2) * Fraction(11, 10))
        fc_size = next((n for n in (24, 48, 64, 96, 128) if n >= per_fabric), 0)
        fc_switches = 2
        if not fc_size:
            fc_size = ceil(Fraction(per_fabric, 48)) * 48
            warn("FC_DIRECTOR", f"{label}mỗi fabric cần {per_fabric} cổng FC, phải dùng SAN director.", "storage_design")
    isp = [link for link in cloud["links"] if (link["key"] in ("internet", "private")) == dc and link["key"] in ("internet", "private", "dr_internet", "replication")]
    wan_links = sum(link["count"] for link in isp)
    wan_switches = 2
    wan_speed = max([10, *(optic(exact(link["gbps"]))[0] for link in isp)])

    # Racks and power
    equipment = [
        # name, quantity, rack units each, kW each, power cords each
        ("Server ảo hoá", hosts, 2, "0.8", 2),
        ("Server GPU", gpu_hosts, 4, "3", 4),
        ("Node lưu trữ đối tượng", object_nodes, 2, "0.6", 2),
        ("Server sao lưu", backup_servers, 4, "0.8", 2),
        ("Storage, tủ điều khiển", arrays, 4, "1.5", 4),
        ("Khay ổ đĩa mở rộng", ceil(Fraction(max(0, (0 if hci else ssd_disks) - 24), 24)) + ceil(Fraction(hdd_disks, 12)), 2, "0.4", 2),
        ("Tường lửa", fw_count, 2, "0.6", 2),
        ("WAF, cân bằng tải", adc, 1, "0.4", 2),
        ("Switch leaf", leaves, 1, "0.5", 2),
        ("Switch spine", spines, 1, "0.5", 2),
        ("Switch SAN", fc_switches, 1, "0.3", 2),
        ("Switch WAN", wan_switches, 1, "0.1", 1),
        ("Switch quản trị", oob, 1, "0.1", 1),
    ]
    layout = [{"name": n, "qty": q, "u": u, "kw": number(exact(kw)), "cords": c} for n, q, u, kw, c in equipment if q]
    units = sum(e["qty"] * e["u"] for e in layout)
    power = sum((e["qty"] * exact(e["kw"]) for e in layout), Fraction(0))
    racks = max(ceil(Fraction(units, RACK_UNITS)), ceil(power / a["rack_kw"]))
    oob_ports = oob_base + leaves + spines + fc_switches + wan_switches + racks * 2
    if oob_ports > oob * 46:
        warn("OOB_PORTS", f"{label}{oob_ports} cổng quản trị, cần thêm switch quản trị.", "assumptions.rack_kw")

    # Parts list
    p = Parts(a["spare_parts_pct"], show)
    nic = f"{ports // 2} card mạng 2 cổng {OPTIC[speed]}"
    hba = ", card HBA 2 cổng FC 32G kèm module quang" if data.storage_design == "fc" else ""
    base = "hai nguồn, quản trị từ xa có license, ray rack, dây nguồn"
    p.section = "Server"
    p.add("Server ảo hoá", f"2 CPU, tổng ≥ {host_cores} core; RAM ≥ {show(host_ram)} GB; 2 ổ SSD khởi động RAID 1; {nic}{hba}{f'; {per_host} ổ SSD NVMe {show(ssd)} TB cho dữ liệu' if per_host else ''}; {base}", hosts, "bộ", f"Theo CPU cần {by_cpu}, theo RAM cần {by_ram}, thêm {spare} dự phòng, tối thiểu {MIN_CLUSTER[data.storage_design]} server một cụm")
    p.add("Server GPU", f"2 CPU, tổng ≥ {host_cores} core; RAM ≥ {show(host_ram)} GB; đủ khe, nguồn và tản nhiệt cho {show(a['gpus_per_host'])} GPU; {nic}{hba}; {base}", gpu_hosts, "bộ", f"{len(gpu_vms)} máy ảo có GPU: theo GPU cần {gpu_limits[0]}, theo CPU cần {gpu_limits[1]}, theo RAM cần {gpu_limits[2]}")
    for name, count in gpus.items():
        p.add(f"Card GPU {name}", "Hoặc tương đương; kèm cáp nguồn GPU và license phần mềm GPU nếu hãng yêu cầu", count, "card", "Mỗi máy ảo AI một card")
    p.section = "Lưu trữ, sao lưu"
    if arrays and not hci:
        p.add(
            "Storage SAN" if data.storage_design == "fc" else "Storage IP",
            f"Hai controller chạy đồng thời; vùng SSD dùng được ≥ {show(ceil(ssd_usable))} TB ({ssd_disks} ổ {show(ssd)} TB gồm ổ dự phòng); {array_ports} cổng {'FC 32G kèm module quang' if data.storage_design == 'fc' else OPTIC[speed]}; hai nguồn; đủ khay và cáp",
            arrays, "bộ", f"{show(round(ssd_tb, 1))} TB sau tăng trưởng, chứa tối đa {show(a['fill_target_pct'])}%, RAID còn {show(a['raid_pct'])}%, chưa tính nén",
        )
        p.add("Khay ổ HDD mở rộng cho storage", f"Khay 12 ổ kèm cáp SAS dự phòng hai đường; tổng {hdd_disks} ổ NL-SAS {show(hdd)} TB; dùng được ≥ {show(ceil(hdd_usable))} TB", ceil(Fraction(hdd_disks, 12)), "khay", f"{show(round(hdd_tb, 1))} TB dữ liệu Block HDD")
    elif arrays:
        p.add("Storage dung lượng lớn", f"Hai controller; {hdd_disks} ổ NL-SAS {show(hdd)} TB; dùng được ≥ {show(ceil(hdd_usable))} TB; {array_ports} cổng {OPTIC[speed]}; hai nguồn", arrays, "bộ", f"{show(round(hdd_tb, 1))} TB dữ liệu Block HDD, không đặt trên SSD của cụm HCI")
    p.add("Node lưu trữ đối tượng S3", f"{object_per_node} ổ HDD {show(hdd)} TB, 2 ổ SSD cho metadata, 2 ổ khởi động; {nic}; {base}", object_nodes, "bộ", f"{show(round(object_tb, 1))} TB sau tăng trưởng, erasure coding còn {show(a['ec_pct'])}%")
    each = ceil(Fraction(backup_disks, backup_servers)) if backup_servers else 0
    p.add("Server sao lưu kèm ổ đĩa", f"2 CPU, RAM ≥ 256 GB; {each} ổ HDD {show(hdd)} TB RAID 6, 2 ổ khởi động; {nic}{hba}; kho bất biến, không sửa xoá được; {base}", backup_servers, "bộ", f"{show(round(backup_tb, 1))} TB bản sao lưu sau tăng trưởng, để riêng khỏi storage chính{'' if dc else ' (bản sao cách biệt của DC1)'}")
    offsite = cloud["backup"]["offsite_gb"]
    if dc and offsite and not cloud["dr_total"]["machines"]:
        p.add("Kho sao lưu thứ hai, đặt nơi khác", f"Dùng được ≥ {show(ceil(offsite * growth / 1000 / fill))} TB, không sửa xoá được: thiết bị riêng hoặc thuê dịch vụ lưu trữ", 1, "gói", "Bản sao cách biệt. Chưa gồm trong tủ rack của DC1")

    p.section = "Bảo mật"
    load_fw = a["firewall_load_pct"] / 100
    for f in firewalls:
        gbps = max(Fraction(1), round_up(exact(f["need_gbps"]) / load_fw))
        p.add(f["layer"].split("· ")[-1][:1].upper() + f["layer"].split("· ")[-1][1:], f"Threat Protection và kiểm tra SSL ≥ {show(gbps)} Gbps; ≥ 4 cổng SFP28 25G; IPS, chống mã độc, lọc ứng dụng; hai nguồn; phụ kiện gắn rack", f["count"], "bộ", f"Tải {show(round(exact(f['need_gbps']), 2))} Gbps, chạy tối đa {show(a['firewall_load_pct'])}%, một cặp dự phòng")
    prot = cloud["protection"]
    waf, waf_rps, tls = (prot["waf_gbps"], prot["waf_rps"], prot["tls_per_second"]) if dc else (prot["dr_waf_gbps"], prot["dr_waf_rps"], prot["dr_tls_per_second"])
    p.add("WAF kèm cân bằng tải (ADC)", f"HTTPS ≥ {show(max(waf, 1))} Gbps; ≥ {show(waf_rps)} yêu cầu/giây; ≥ {show(tls)} phiên TLS mới/giây; {prot['domains']} ứng dụng; hai nguồn", adc, "bộ", "Một cặp dự phòng, đặt trước DMZ")

    p.section = "Thiết bị mạng"
    fc_name = OPTIC[speed]
    if spines:
        p.add("Switch spine", f"Layer 3, ≥ {leaves * per_leaf // spines} cổng QSFP28 100G, hai nguồn, EVPN-VXLAN", spines, "bộ", f"{leaves} leaf, mỗi leaf {per_leaf} đường lên")
    p.add("Switch leaf" if spines else "Switch lõi DC", f"Layer 3, 48 cổng {fc_name}, ≥ {per_leaf + 4} cổng QSFP28 100G, hai nguồn, MLAG{', EVPN-VXLAN' if spines else ''}; chiều gió theo lối lạnh", leaves, "bộ", f"{leaf_ports} cổng đang dùng, chia hai switch mỗi cặp")
    p.add("Switch quản trị", "48 cổng Gigabit RJ45, 4 cổng SFP+ 10G", oob, "bộ", f"{oob_ports} cổng quản trị của server, storage, switch, PDU")
    p.add("Switch WAN", f"≥ 8 cổng {OPTIC[wan_speed]}, chia đường nhà mạng cho hai tường lửa", wan_switches, "bộ", f"{wan_links} đường truyền vào")
    p.add("Switch SAN Fibre Channel" if fc_size <= 128 else "SAN director Fibre Channel", f"≥ {fc_size} cổng FC 32G đã kích hoạt license, hai nguồn", fc_switches, "bộ", f"{fc_ports} cổng FC, chia hai fabric tách rời")

    p.section = "Module quang, cáp kết nối"
    p.add_spare(f"Cáp DAC {speed}G, 3 đến 5 m", f"{fc_name}, tương thích card mạng server và switch", server_cables + array_eth, "sợi", "Mỗi cổng server, storage một sợi")
    p.add("Cáp DAC 25G, 3 m", "SFP28, nối tường lửa và WAF với switch", fw_count * 2 + adc * 2, "sợi", "Hai sợi mỗi thiết bị")
    p.add("Cáp DAC 100G, 1 m", "QSFP28, nối hai switch trong cặp", pairs * 2, "sợi", "Hai sợi mỗi cặp switch")
    p.add("Cáp DAC 10G, 5 m", "SFP+, nối switch quản trị về switch lõi", oob * 2, "sợi", "Hai sợi mỗi switch quản trị")
    p.add_spare("Module quang QSFP28 100G SR4", "Đa mode OM4, đầu MPO-12, đúng hãng switch hoặc được hãng hỗ trợ", fabric_links * 2, "cái", "Hai đầu mỗi đường leaf đến spine")
    p.add_spare("Module quang FC 32G SW", "Đa mode, đầu LC, cho switch SAN", fc_ports, "cái", "Mỗi cổng FC một module")
    wan_kinds: dict[str, int] = {}
    for link in isp:
        kind = optic(exact(link["gbps"]))[1]
        wan_kinds[kind] = wan_kinds.get(kind, 0) + link["count"]
    for kind, count in wan_kinds.items():
        p.add_spare(f"Module quang {kind} LR", "Đơn mode, đầu LC, đầu phía khách hàng", count, "cái", "Mỗi đường truyền một module")
    p.add(f"Cáp DAC {wan_speed}G, 3 m, nối switch WAN với tường lửa", OPTIC[wan_speed], wan_links * 2, "sợi", "Mỗi đường truyền tới hai tường lửa")
    p.add_spare("Module quang SFP+ 10G SR", "Đa mode, đầu LC, tương thích cả hai đầu", uplinks * 2, "cái", "Hai đầu đường nối sang mạng hiện có")

    p.section = "Dây nhảy, đấu nối"
    p.add_spare("Dây nhảy quang MPO-12, 10 đến 15 m", "Đa mode OM4, kiểm tra cực tính", fabric_links, "sợi", "Leaf đến spine")
    p.add_spare("Dây nhảy quang LC-LC đôi, 5 đến 10 m", "Đa mode OM4, cho SAN", fc_ports, "sợi", "Mỗi cổng FC một sợi")
    p.add_spare("Dây nhảy quang LC-LC đôi, 3 m", "Đa mode OM4, nối sang mạng hiện có qua ODF", uplinks * 2, "sợi", "Hai đầu mỗi đường")
    p.add_spare("Dây nhảy quang LC-LC đôi, 5 m, đơn mode", "OS2, từ ODF nhà mạng tới switch WAN", wan_links, "sợi", "Mỗi đường truyền một sợi")
    ha = fw_count + adc
    p.add_spare("Dây nhảy Cat6, 1 đến 5 m", "Đúc sẵn hai đầu RJ45", oob_ports + ha, "sợi", "Cổng quản trị và đồng bộ HA")
    p.add("Hộp phối quang ODF 24 sợi", "Gắn rack, đủ adapter, dây hàn quang, khay hàn", 2, "bộ", "Một cho nhà mạng, một cho mạng hiện có")
    p.add("Vật tư phụ", "Nhãn, dây rút velcro, máng cáp trên tủ, ốc cage nut", 1, "gói", "Theo khảo sát phòng máy")

    if data.facility != "none":
        p.section = "Tủ rack, nguồn điện"
        cords = sum(e["qty"] * e["cords"] for e in layout)
        p.add("Tủ rack 42U", "Sâu 1200 mm, cửa lưới, thanh tiếp địa, khay và ốc", racks, "tủ", f"{units}U thiết bị, {show(power)} kW, mỗi tủ tối đa {RACK_UNITS}U và {show(a['rack_kw'])} kW")
        p.add("Thanh nguồn PDU", f"Lắp dọc, đo dòng, ổ C13 và C19, ≥ {show(a['rack_kw'])} kW", racks * 2, "thanh", "Hai nguồn A và B mỗi tủ")
        p.add_spare("Dây nguồn C13/C14, C19/C20", "Đúng chuẩn ổ của PDU, hai màu cho nguồn A và B", cords, "sợi", "Mỗi bộ nguồn một sợi")
        p.add("Thanh quản lý cáp 1U", "Gắn rack, có nắp", leaves + spines + fc_switches + wan_switches + oob, "thanh", "Một thanh mỗi switch")
        p.add("Tấm che U trống 1U", "Gắn không cần dụng cụ", max(0, racks * 42 - units), "tấm", "Che hết phần trống để giữ luồng gió")
        if data.facility == "full":
            kva = power / Fraction(9, 10) * Fraction(5, 4)
            size = next((s for s in UPS_STEPS if s >= kva), Fraction(ceil(kva / 100) * 100))
            p.add(f"UPS {show(size)} kVA", "Online, kèm ắc quy và tủ phân phối; thời gian lưu điện khách xác nhận", 2, "bộ", f"Hai nhánh A và B, mỗi nhánh đủ {show(power)} kW, dư 25%")
            p.add("Điều hoà chính xác 30 kW", "Làm lạnh theo hàng hoặc theo phòng", ceil(power * Fraction(115, 100) / 30) + 1, "bộ", "Đủ tải nhiệt khi hỏng một máy")

    virtual = hosts + gpu_hosts
    total_vms = len(vms) + extra_count
    p.section = "License, bảo hành"
    p.add("License ảo hoá", f"Tính theo core, gồm quản lý tập trung, {years} năm", virtual * host_cores, "core", f"{virtual} server × {host_cores} core")
    p.add("License hệ điều hành máy ảo", f"Hệ điều hành có hỗ trợ của hãng, {years} năm; bỏ nếu dùng bản cộng đồng", total_vms, "máy", "Mỗi máy ảo một license, hoặc đổi sang tính theo core")
    p.add("License sao lưu", f"Theo máy ảo hoặc dung lượng, {years} năm", len(vms), "máy", "Mọi máy ảo ứng dụng")
    p.add("License bảo mật tường lửa", f"IPS, chống mã độc, lọc web, kiểm soát ứng dụng, {years} năm", fw_count, "bộ", "Mỗi tường lửa một license")
    p.add("License WAF, ADC", f"Theo thông lượng và tính năng, {years} năm", adc, "bộ", "Mỗi thiết bị một license")
    if spines:
        p.add("License Layer 3, EVPN-VXLAN", f"{years} năm hoặc vĩnh viễn; bỏ nếu có sẵn", leaves + spines, "bộ", "Mỗi switch một license")
    if dc:
        s = services
        for solution, name, spec, qty, unit, reason in (
            ("siem", "SIEM", f"{show(s['eps'])} EPS, {s['targets']} nguồn log, {years} năm", 1, "gói", "Lưu trực tuyến 3 tháng, lưu trữ 12 tháng"),
            ("pam", "PAM", f"{s['targets']} máy đích, {years} năm", s["admins"], "người", "Mỗi quản trị viên một license"),
            ("mfa", "Xác thực 2 yếu tố", f"{years} năm", s["admins"], "người", "Tài khoản quản trị"),
            ("edr", "Antivirus/EDR", f"{years} năm", s["endpoints"] + extra_count, "máy", "Máy chủ, máy ATTT và máy quản trị"),
            ("dbf", "Tường lửa cơ sở dữ liệu", f"{years} năm", s["databases"], "máy", "Mỗi máy chủ CSDL"),
            ("dlp", "DLP", f"{years} năm", s["dlp_licenses"], "máy", "Máy chứa dữ liệu nhạy cảm và máy quản trị"),
            ("scan", "Rà quét lỗ hổng", f"{s['targets']} IP, {prot['domains']} ứng dụng web, {years} năm", 1, "gói", "Rà quét định kỳ"),
            ("patch", "Quản lý bản vá", f"{years} năm", s["machines"] + extra_count, "máy", "Mọi máy chủ"),
            ("nms", "Giám sát hạ tầng (NMS)", f"{years} năm", s["monitored"], "đối tượng", "Máy ảo, thiết bị, dịch vụ"),
        ):
            if solution in chosen:
                p.add(f"License {name}", spec, qty, unit, reason)
    hardware = servers + arrays + fw_count + adc + leaves + spines + oob + wan_switches + fc_switches
    p.add("Bảo hành, hỗ trợ của hãng", f"24x7, đổi linh kiện trong 4 giờ hoặc ngày làm việc kế tiếp, giữ lại ổ cứng hỏng, {years} năm", hardware, "thiết bị", "Mọi server, storage, thiết bị mạng và bảo mật")

    p.section = "Dịch vụ, thuê ngoài"
    p.add("Thiết kế, lắp đặt, cấu hình", "Mạng, bảo mật, server, storage, ảo hoá, sao lưu; kiểm thử hỏng từng phần", 1, "gói", f"{hardware} thiết bị")
    p.add("Chuyển đổi hệ thống", "Kế hoạch cắt chuyển, phương án quay lui, làm ngoài giờ", 1, "gói", "")
    p.add("Đào tạo, hồ sơ hoàn công", "Sơ đồ, bảng đấu nối, địa chỉ IP, file cấu hình", 1, "gói", "")
    for link in isp:
        p.add(f"Thuê {link['name'].split('· ')[-1]}", f"{show(link['gbps'])} Gbps mỗi kênh, {link['plan']}", link["count"], "kênh", link["note"])
    if "ddos" in chosen:
        p.add("Chống DDoS của nhà mạng", f"Hấp thụ ≥ {show(prot['ddos_gbps'])} Gbps, lưu lượng sạch {show(prot['clean_gbps'])} Gbps" if dc else f"Lưu lượng sạch {show(prot['dr_clean_gbps'])} Gbps", 1, "gói", "Tấn công lớn phải lọc ở nhà mạng, thiết bị tại chỗ không đỡ được")

    # Connection table, also the legend of the drawing
    links = []

    def connect(a_end: str, b_end: str, count: int, speed_name: str, medium: str, connector: str, kind: str) -> None:
        if count:
            links.append({"from": a_end, "to": b_end, "count": count, "speed": speed_name, "medium": medium, "connector": connector, "kind": kind})

    core = "Switch leaf" if spines else "Switch lõi DC"
    for link in isp:
        connect("Nhà mạng: " + link["name"].split("· ")[-1], "Switch WAN", link["count"], f"{show(link['gbps'])} Gbps", "Quang đơn mode OS2", "LC, module LR", "smf")
    connect("Switch WAN", "Tường lửa", wan_links * 2, f"{wan_speed} Gbps", "Đồng DAC", OPTIC[wan_speed], "copper")
    connect("Tường lửa", core, fw_count * 2, "25 Gbps", "Đồng DAC", "SFP28", "copper")
    connect("WAF, cân bằng tải", core, adc * 2, "25 Gbps", "Đồng DAC", "SFP28", "copper")
    connect("Switch leaf", "Switch spine", fabric_links, "100 Gbps", "Quang đa mode OM4", "MPO-12, module SR4", "mmf")
    connect(core, f"{core} cùng cặp", pairs * 2, "100 Gbps", "Đồng DAC", "QSFP28", "copper")
    connect("Server, node lưu trữ, sao lưu", core, server_cables, f"{speed} Gbps", "Đồng DAC", fc_name, "copper")
    connect("Storage", core, array_eth, f"{speed} Gbps", "Đồng DAC", fc_name, "copper")
    connect("Server, sao lưu", "Switch SAN", fc_ports - arrays * array_ports if fc_ports else 0, "FC 32G", "Quang đa mode OM4", "LC, module SW", "fc")
    connect("Storage", "Switch SAN", arrays * array_ports if fc_ports else 0, "FC 32G", "Quang đa mode OM4", "LC, module SW", "fc")
    connect(core, "Mạng hiện có", uplinks, "10 Gbps", "Quang đa mode OM4", "LC, module SR", "mmf")
    connect("Cổng quản trị mọi thiết bị", "Switch quản trị", oob_ports, "1 Gbps", "Đồng Cat6", "RJ45", "mgmt")
    connect("Switch quản trị", core, oob * 2, "10 Gbps", "Đồng DAC", "SFP+", "copper")

    return {
        "site": site,
        "name": where,
        "vms": len(vms),
        "extra": extra,
        "extra_vms": extra_count,
        "app_vcpu": app_vcpu,
        "db_vcpu": db_vcpu,
        "ram_gb": ram,
        "growth": number(growth),
        "need_cores": number(need_cores, 2),
        "need_ram_gb": number(need_ram, 2),
        "cores_per_host": number(cores_per_host),
        "ram_per_host": number(ram_per_host),
        "hosts_by_cpu": by_cpu,
        "hosts_by_ram": by_ram,
        "min_cluster": MIN_CLUSTER[data.storage_design],
        "hosts": hosts,
        "gpu_vms": len(gpu_vms),
        "gpu_vcpu": gpu_vcpu,
        "gpu_ram_gb": gpu_ram,
        "gpu_limits": gpu_limits,
        "gpu_hosts": gpu_hosts,
        "ssd_tb": number(ssd_tb),
        "ssd_usable_tb": number(ssd_usable),
        "ssd_disks": ssd_disks,
        "hdd_tb": number(hdd_tb),
        "hdd_usable_tb": number(hdd_usable),
        "hdd_disks": hdd_disks,
        "object_tb": number(object_tb),
        "object_usable_tb": number(object_usable),
        "object_nodes": object_nodes,
        "object_disks": object_nodes * object_per_node,
        "backup_tb": number(backup_tb),
        "backup_usable_tb": number(backup_usable),
        "backup_disks": backup_disks,
        "backup_servers": backup_servers,
        "arrays": arrays,
        "servers": servers,
        "firewalls": fw_count,
        "adc": adc,
        "leaves": leaves,
        "spines": spines,
        "leaf_ports": leaf_ports,
        "oob": oob,
        "wan_switches": wan_switches,
        "fc_switches": fc_switches,
        "fc_ports": fc_ports,
        "racks": racks,
        "rack_units": units,
        "power_kw": number(power),
        "layout": layout,
        "links": links,
        "parts": p.rows,
        "questions": questions(data, site, gpu_hosts, hdd_tb, object_tb, bool(spines)),
    }


def questions(data: Dossier, site: str, gpu_hosts: int, hdd_tb: Fraction, object_tb: Fraction, spines: bool) -> list[str]:
    ask = [
        "Số đo tải thật (CPU, RAM, dung lượng, IOPS) của hệ thống đang chạy, để thay cho số cấp phát trong danh sách máy.",
        "Mức tăng trưởng dữ liệu và người dùng mỗi năm, để thay cho mức dự phòng giả định.",
        "Phần mềm tính phí theo core (CSDL thương mại) có chạy trên cụm này không. Số core mỗi server ảnh hưởng trực tiếp tới license.",
        "Hệ điều hành và hypervisor khách muốn dùng, bản cộng đồng hay có hỗ trợ của hãng.",
        "Phòng máy còn bao nhiêu U, bao nhiêu kW mỗi tủ, đủ hai nguồn A và B không, ổ PDU là C13 hay C19.",
        "Chiều gió của switch theo lối lạnh và lối nóng. Đặt sai mã quạt, nguồn thì phải đổi cả bộ.",
        "Nhà mạng bàn giao bằng cổng quang hay RJ45, loại module, có đủ IP tĩnh cho cặp tường lửa không.",
        "Đầu mạng hiện có còn trống cổng 10G không, có nhận module cùng loại không, loại sợi quang của tuyến nối.",
        "Phụ kiện đi kèm từng mã hàng: nguồn thứ hai, quạt, ray rack, dây nguồn, license cổng. Nhiều hãng bán rời.",
        "Thời gian lưu bản sao, mục tiêu RPO và RTO của từng hệ thống, nơi đặt bản sao cách biệt.",
        "Hệ thống nào phải chuyển đổi, thời gian được dừng, có cần chạy song song không.",
    ]
    if data.level >= 3:
        ask.append("Vùng DMZ dùng chung cụm server với vùng trong, hay phải tách cụm vật lý riêng theo yêu cầu của đơn vị thẩm định cấp độ.")
    if gpu_hosts:
        ask.append("Mẫu GPU còn bán không, một server gắn được mấy card, có cần server GPU dự phòng không.")
    if hdd_tb or object_tb:
        ask.append("Dung lượng kho đối tượng trong danh sách là dung lượng thô hay dùng được. Nếu là thô thì đang tính dư.")
    if data.storage_design == "fc":
        ask.append("Switch SAN: đã kích hoạt license đủ số cổng chưa, module quang của HBA và storage có kèm theo không.")
    if spines:
        ask.append("Khoảng cách thật giữa các tủ, để chọn chiều dài dây MPO và module quang.")
    if site == "dr":
        ask.append("DR phải chạy đủ tải hay một phần tải khi DC1 dừng, ai quyết định chuyển đổi, bao lâu diễn tập một lần.")
    return ask
