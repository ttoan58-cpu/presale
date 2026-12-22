"""Virtualization cluster sizing, formula version 1.0.0.

RELEASED: do not edit. Copy to a new module and register a new version instead.
Memory is in GB where 1 GB = 2^30 bytes, the unit DIMMs and hypervisors use.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.engine import (
    AssumptionUsed,
    Check,
    Finding,
    Formula,
    Outcome,
    TraceStep,
    ceil,
    exact,
    number,
)

FORMULA_ID = "server.virtualization"
VERSION = "1.0.0"

SRC_RATIO = "https://blogs.vmware.com/cloud-foundation/2025/06/04/vcpu-to-pcpu-ratio-guidelines/"
SRC_NUMA = "https://knowledge.broadcom.com/external/article/438023/rightsizing-virtual-machines-on-esxi-80.html"
SRC_HA = "https://docs.vmware.com/en/VMware-Cloud-Foundation/4.5/vcf-vi-workload-domain-design/GUID-8907DABF-5FA2-4BF6-BD6E-CD93435C0CB2.html"
SRC_DIMM = "https://lenovopress.lenovo.com/lp1702-balanced-memory-configurations-with-4th-generation-amd-epyc-processors"

UNCONFIRMED = "Ước lượng ban đầu, chưa có nguồn từ hãng. Cần người phụ trách xác nhận."

# field: (value, unit, label, rationale, source)
DEFAULTS: dict[str, tuple[int, str, str, str, str | None]] = {
    "horizon_years": (3, "năm", "Số năm tính tăng trưởng", "Đặc tả nêu 3 đến 5 năm; lấy mức thấp.", None),
    "cpu_target_pct": (80, "%", "Tải CPU tối đa", UNCONFIRMED, None),
    "ram_target_pct": (80, "%", "Tải RAM tối đa", UNCONFIRMED, None),
    "hypervisor_cores": (2, "core", "Core dành cho hypervisor mỗi server", UNCONFIRMED, None),
    "hypervisor_ram_gb": (32, "GB", "RAM dành cho hypervisor mỗi server", UNCONFIRMED, None),
    "vm_ram_overhead_pct": (1, "%", "RAM phụ trội mỗi máy ảo", UNCONFIRMED, None),
    "host_failures": (1, "server", "Số server được phép hỏng", "Thiết kế VCF dự phòng cho một server hỏng.", SRC_HA),
    "min_hosts": (2, "server", "Số server tối thiểu của cụm", "Cần ít nhất hai server để máy ảo chạy lại khi một server hỏng.", None),
    "max_vcpu_per_core": (4, "vCPU/core", "Ngưỡng cảnh báo vCPU trên core", UNCONFIRMED, None),
}
DEFAULT_RATIO = 1

Percent = Annotated[float, Field(gt=0, le=100)]


class WorkloadGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    vm_count: int = Field(ge=1, le=100_000)
    vcpu_per_vm: int = Field(ge=1, le=1024)
    ram_gb_per_vm: float = Field(gt=0, le=65_536)
    vcpu_per_core: float | None = Field(default=None, ge=0.1, le=20)


class ServerInput(BaseModel):
    """Fields left as None use a default that is reported as an assumption."""

    model_config = ConfigDict(extra="forbid")

    workloads: list[WorkloadGroup] = Field(min_length=1, max_length=200)
    growth_pct_per_year: float = Field(ge=0, le=200)
    horizon_years: int | None = Field(default=None, ge=0, le=10)

    sockets: int = Field(ge=1, le=8)
    cores_per_socket: int = Field(ge=1, le=512)
    dimms_per_socket: int = Field(ge=1, le=48)
    dimm_gb: int = Field(ge=4, le=1024)
    memory_channels_per_socket: int | None = Field(default=None, ge=1, le=24)
    dimm_slots_per_socket: int | None = Field(default=None, ge=1, le=48)

    cpu_target_pct: Percent | None = None
    ram_target_pct: Percent | None = None
    hypervisor_cores: int | None = Field(default=None, ge=0, le=128)
    hypervisor_ram_gb: float | None = Field(default=None, ge=0, le=4096)
    vm_ram_overhead_pct: float | None = Field(default=None, ge=0, le=100)
    max_vcpu_per_core: float | None = Field(default=None, ge=0.1, le=20)

    host_failures: int | None = Field(default=None, ge=0, le=8)
    min_hosts: int | None = Field(default=None, ge=1, le=64)
    chosen_hosts: int | None = Field(default=None, ge=1, le=10_000)

    nic_ports: int | None = Field(default=None, ge=1, le=64)
    nic_speed_gbps: float | None = Field(default=None, gt=0, le=1600)
    peak_network_gbps: float | None = Field(default=None, ge=0, le=1_000_000)


def _t(value: Fraction | int) -> str:
    return f"{number(value):,}".replace(",", " ").replace(".", ",")


def run(data: ServerInput) -> Outcome:
    values = data.model_dump()
    assumptions: list[AssumptionUsed] = []
    for field, (default, unit, label, rationale, source) in DEFAULTS.items():
        if values[field] is None:
            values[field] = default
            assumptions.append(
                AssumptionUsed(field=field, label=label, value=default, unit=unit, rationale=rationale, source=source)
            )
    for index, group in enumerate(values["workloads"]):
        if group["vcpu_per_core"] is None:
            group["vcpu_per_core"] = DEFAULT_RATIO
            assumptions.append(
                AssumptionUsed(
                    field=f"workloads.{index}.vcpu_per_core",
                    label=f"vCPU trên core, nhóm {group['name']}",
                    value=DEFAULT_RATIO,
                    unit="vCPU/core",
                    rationale="VMware khuyên bắt đầu từ 1:1, chỉ tăng khi đo được mức tranh chấp thấp.",
                    source=SRC_RATIO,
                )
            )

    out = Outcome(
        formula_id=FORMULA_ID, formula_version=VERSION, normalized_input=values, results=None, assumptions=assumptions
    )

    def step(key: str, label: str, expression: str, substitution: str, value: Fraction | int, unit: str) -> None:
        out.trace.append(
            TraceStep(key=key, label=label, expression=expression, substitution=substitution, value=number(value), unit=unit)
        )

    def error(code: str, message: str, field: str | None = None) -> None:
        out.errors.append(Finding(code=code, severity="error", message=message, field=field))

    def warn(code: str, message: str, field: str | None = None) -> None:
        out.warnings.append(Finding(code=code, severity="warning", message=message, field=field))

    def check(code: str, label: str, status: str, detail: str) -> None:
        out.checks.append(Check(code=code, label=label, status=status, detail=detail))

    # Capacity of one host
    sockets, cores_per_socket = values["sockets"], values["cores_per_socket"]
    dimms, dimm_gb = values["dimms_per_socket"], values["dimm_gb"]
    failures = values["host_failures"]
    cpu_target = exact(values["cpu_target_pct"]) / 100
    ram_target = exact(values["ram_target_pct"]) / 100

    host_cores = sockets * cores_per_socket
    host_ram = sockets * dimms * dimm_gb
    net_cores = host_cores - values["hypervisor_cores"]
    net_ram = host_ram - exact(values["hypervisor_ram_gb"])
    step("host_cores", "Core vật lý mỗi server", "socket × core mỗi socket", f"{sockets} × {cores_per_socket}", host_cores, "core")
    step("host_ram", "RAM mỗi server", "socket × số DIMM mỗi socket × dung lượng DIMM", f"{sockets} × {dimms} × {dimm_gb}", host_ram, "GB")
    step("net_cores", "Core còn lại cho máy ảo", "core vật lý − core hypervisor", f"{host_cores} − {values['hypervisor_cores']}", net_cores, "core")
    step("net_ram", "RAM còn lại cho máy ảo", "RAM − RAM hypervisor", f"{host_ram} − {_t(exact(values['hypervisor_ram_gb']))}", net_ram, "GB")
    if net_cores <= 0:
        error("HOST_CPU_EXHAUSTED", "Hypervisor dùng hết core của server.", "hypervisor_cores")
    if net_ram <= 0:
        error("HOST_RAM_EXHAUSTED", "Hypervisor dùng hết RAM của server.", "hypervisor_ram_gb")

    slots, channels = values["dimm_slots_per_socket"], values["memory_channels_per_socket"]
    if slots is None:
        check("DIMM_SLOTS", "Đủ khe cắm RAM", "not_evaluated", "Chưa nhập số khe RAM mỗi socket.")
    elif dimms > slots:
        error("DIMM_SLOTS_EXCEEDED", f"Cần {dimms} DIMM mỗi socket nhưng chỉ có {slots} khe.", "dimms_per_socket")
        check("DIMM_SLOTS", "Đủ khe cắm RAM", "fail", f"{dimms} DIMM trên {slots} khe mỗi socket.")
    else:
        check("DIMM_SLOTS", "Đủ khe cắm RAM", "pass", f"{dimms} DIMM trên {slots} khe mỗi socket.")
    if channels is None:
        check("DIMM_BALANCE", "RAM cắm đủ kênh", "not_evaluated", "Chưa nhập số kênh RAM mỗi socket.")
    elif dimms % channels:
        warn("DIMM_UNBALANCED", f"{dimms} DIMM không chia đều cho {channels} kênh RAM, băng thông bộ nhớ sẽ giảm.", "dimms_per_socket")
        check("DIMM_BALANCE", "RAM cắm đủ kênh", "warn", f"{dimms} DIMM trên {channels} kênh mỗi socket.")
    else:
        check("DIMM_BALANCE", "RAM cắm đủ kênh", "pass", f"{dimms} DIMM trên {channels} kênh mỗi socket.")

    # Demand at the end of the horizon
    growth = (1 + exact(values["growth_pct_per_year"]) / 100) ** values["horizon_years"]
    step("growth", "Hệ số tăng trưởng", "(1 + tăng trưởng mỗi năm) ^ số năm", f"(1 + {_t(exact(values['growth_pct_per_year']))}%) ^ {values['horizon_years']}", growth, "lần")
    overhead = 1 + exact(values["vm_ram_overhead_pct"]) / 100
    total_vms = total_vcpu = 0
    need_cores = need_ram = Fraction(0)
    for index, group in enumerate(values["workloads"]):
        name, vcpu, ram, ratio = group["name"], group["vcpu_per_vm"], exact(group["ram_gb_per_vm"]), exact(group["vcpu_per_core"])
        vms = ceil(group["vm_count"] * growth)
        cores, memory = Fraction(vms * vcpu) / ratio, vms * ram * overhead
        step(f"vms_{index}", f"{name}: số máy ảo cuối kỳ", "làm tròn lên (số máy ảo × hệ số tăng trưởng)", f"⌈{group['vm_count']} × {_t(growth)}⌉", vms, "máy ảo")
        step(f"cores_{index}", f"{name}: core cần", "máy ảo × vCPU ÷ (vCPU trên core)", f"{vms} × {vcpu} ÷ {_t(ratio)}", cores, "core")
        step(f"ram_{index}", f"{name}: RAM cần", "máy ảo × RAM × (1 + phụ trội)", f"{vms} × {_t(ram)} × {_t(overhead)}", memory, "GB")
        total_vms += vms
        total_vcpu += vms * vcpu
        need_cores += cores
        need_ram += memory

        field = f"workloads.{index}"
        if vcpu > host_cores:
            error("VM_WIDER_THAN_HOST", f"{name}: {vcpu} vCPU, nhiều hơn {host_cores} core của một server.", f"{field}.vcpu_per_vm")
        elif vcpu > cores_per_socket:
            warn("VM_SPANS_NUMA_CPU", f"{name}: {vcpu} vCPU, nhiều hơn {cores_per_socket} core của một socket nên chạy qua nhiều NUMA node.", f"{field}.vcpu_per_vm")
        if net_ram > 0:
            if ram * overhead > net_ram:
                error("VM_RAM_EXCEEDS_HOST", f"{name}: mỗi máy cần {_t(ram * overhead)} GB, nhiều hơn {_t(net_ram)} GB còn lại của một server.", f"{field}.ram_gb_per_vm")
            elif ram > dimms * dimm_gb:
                warn("VM_SPANS_NUMA_RAM", f"{name}: {_t(ram)} GB RAM, nhiều hơn {dimms * dimm_gb} GB của một socket nên phải đọc RAM qua NUMA node khác.", f"{field}.ram_gb_per_vm")

    step("need_cores", "Tổng core cần", "cộng core cần của các nhóm", "", need_cores, "core")
    step("need_ram", "Tổng RAM cần", "cộng RAM cần của các nhóm", "", need_ram, "GB")

    if out.errors:
        return out

    # Host count: the load must stay inside the target after the allowed failures
    cpu_per_host, ram_per_host = net_cores * cpu_target, net_ram * ram_target
    step("cpu_per_host", "Core dùng được mỗi server", "core còn lại × tải CPU tối đa", f"{net_cores} × {_t(cpu_target * 100)}%", cpu_per_host, "core")
    step("ram_per_host", "RAM dùng được mỗi server", "RAM còn lại × tải RAM tối đa", f"{_t(net_ram)} × {_t(ram_target * 100)}%", ram_per_host, "GB")
    hosts_cpu, hosts_ram = ceil(need_cores / cpu_per_host), ceil(need_ram / ram_per_host)
    working = max(hosts_cpu, hosts_ram)
    minimum = working + failures
    recommended = max(minimum, values["min_hosts"])
    step("hosts_cpu", "Số server theo CPU", "làm tròn lên (tổng core ÷ core dùng được)", f"⌈{_t(need_cores)} ÷ {_t(cpu_per_host)}⌉", hosts_cpu, "server")
    step("hosts_ram", "Số server theo RAM", "làm tròn lên (tổng RAM ÷ RAM dùng được)", f"⌈{_t(need_ram)} ÷ {_t(ram_per_host)}⌉", hosts_ram, "server")
    step("minimum_hosts", "Số server tối thiểu", "lớn nhất (theo CPU, theo RAM) + server dự phòng", f"max({hosts_cpu}, {hosts_ram}) + {failures}", minimum, "server")
    step("recommended_hosts", "Số server đề xuất", "lớn nhất (tối thiểu, tối thiểu của cụm)", f"max({minimum}, {values['min_hosts']})", recommended, "server")

    # Validate the design that will actually be offered
    hosts = values["chosen_hosts"] or recommended
    survivors = hosts - failures
    if survivors < 1:
        error("NO_SURVIVING_HOST", f"{hosts} server không thể chịu hỏng {failures} server.", "chosen_hosts")
        return out

    def load(need: Fraction, per_host: Fraction | int, count: int) -> Fraction:
        return need / (per_host * count) * 100

    cpu_normal, cpu_failed = load(need_cores, net_cores, hosts), load(need_cores, net_cores, survivors)
    ram_normal, ram_failed = load(need_ram, net_ram, hosts), load(need_ram, net_ram, survivors)
    ratio_failed = Fraction(total_vcpu, survivors * host_cores)
    after = f"khi hỏng {failures} server" if failures else "khi không có server hỏng"
    step("cpu_load_failed", f"Tải CPU {after}", "tổng core cần ÷ (server còn lại × core còn lại)", f"{_t(need_cores)} ÷ ({survivors} × {net_cores})", cpu_failed, "%")
    step("ram_load_failed", f"Tải RAM {after}", "tổng RAM cần ÷ (server còn lại × RAM còn lại)", f"{_t(need_ram)} ÷ ({survivors} × {_t(net_ram)})", ram_failed, "%")
    step("ratio_failed", f"vCPU trên core {after}", "tổng vCPU ÷ (server còn lại × core vật lý)", f"{total_vcpu} ÷ ({survivors} × {host_cores})", ratio_failed, "vCPU/core")

    for code, label, actual, target in (
        ("CPU", "CPU", cpu_failed, cpu_target * 100),
        ("RAM", "RAM", ram_failed, ram_target * 100),
    ):
        detail = f"Tải {label} {_t(round(actual, 1))}% {after}, ngưỡng {_t(target)}%."
        if actual > 100:
            error(f"{code}_INSUFFICIENT_AFTER_FAILURE", f"Thiếu {label} {after}: cần {_t(round(actual, 1))}% năng lực còn lại.", "chosen_hosts")
        elif actual > target:
            warn(f"{code}_ABOVE_TARGET", detail, "chosen_hosts")
        check(f"{code}_AFTER_FAILURE", f"Đủ {label} {after}", "fail" if actual > 100 else "warn" if actual > target else "pass", detail)

    limit = exact(values["max_vcpu_per_core"])
    if ratio_failed > limit:
        warn("CPU_OVERCOMMIT", f"{_t(round(ratio_failed, 2))} vCPU trên core {after}, vượt ngưỡng {_t(limit)}.", "max_vcpu_per_core")
    check("OVERCOMMIT", "vCPU trên core trong ngưỡng", "warn" if ratio_failed > limit else "pass", f"{_t(round(ratio_failed, 2))} {after}, ngưỡng {_t(limit)}.")
    if failures == 0:
        warn("NO_HOST_REDUNDANCY", "Chưa có server dự phòng: hỏng một server là có thể thiếu tài nguyên.", "host_failures")

    ports, speed, traffic = values["nic_ports"], values["nic_speed_gbps"], values["peak_network_gbps"]
    if ports is None:
        check("NIC_REDUNDANCY", "Có đường mạng dự phòng", "not_evaluated", "Chưa nhập số cổng mạng.")
    else:
        if ports < 2:
            warn("NIC_SINGLE_PORT", "Mỗi server chỉ có một cổng mạng, hỏng cổng là mất kết nối.", "nic_ports")
        check("NIC_REDUNDANCY", "Có đường mạng dự phòng", "pass" if ports >= 2 else "warn", f"{ports} cổng mỗi server.")
    if ports is None or speed is None or traffic is None:
        check("NIC_BANDWIDTH", "Đủ băng thông mạng", "not_evaluated", "Cần số cổng, tốc độ cổng và lưu lượng giờ cao điểm.")
    else:
        need_per_host = exact(traffic) / survivors
        available = exact(speed) * max(ports - 1, 1)
        step("network_per_host", f"Băng thông mỗi server {after}", "lưu lượng cao điểm ÷ server còn lại", f"{_t(exact(traffic))} ÷ {survivors}", need_per_host, "Gbps")
        detail = f"Mỗi server cần {_t(round(need_per_host, 1))} Gbps, còn {_t(available)} Gbps khi mất một cổng."
        if need_per_host > available:
            warn("NIC_BANDWIDTH_LOW", detail, "nic_ports")
        check("NIC_BANDWIDTH", "Đủ băng thông mạng", "warn" if need_per_host > available else "pass", detail)

    check("PLACEMENT", "Xếp vừa từng máy ảo lên server", "not_evaluated", "Phiên bản này tính theo tổng tài nguyên, chưa mô phỏng việc xếp từng máy ảo.")
    check("COMPATIBILITY", "Tương thích CPU, RAM, PCIe, GPU", "not_evaluated", "Cần danh mục sản phẩm và quy tắc tương thích của hãng.")

    out.results = {
        "total_vms": total_vms,
        "total_vcpu": total_vcpu,
        "required_cores": number(need_cores, 2),
        "required_ram_gb": number(need_ram, 2),
        "hosts_by_cpu": hosts_cpu,
        "hosts_by_ram": hosts_ram,
        "limiting_resource": "cpu" if hosts_cpu > hosts_ram else "ram" if hosts_ram > hosts_cpu else "both",
        "minimum_hosts": minimum,
        "recommended_hosts": recommended,
        "hosts": hosts,
        "surviving_hosts": survivors,
        "cores_per_host": host_cores,
        "ram_gb_per_host": host_ram,
        "total_cores": hosts * host_cores,
        "total_ram_gb": hosts * host_ram,
        "cpu_load_normal_pct": number(cpu_normal, 1),
        "cpu_load_failed_pct": number(cpu_failed, 1),
        "ram_load_normal_pct": number(ram_normal, 1),
        "ram_load_failed_pct": number(ram_failed, 1),
        "vcpu_per_core_failed": number(ratio_failed, 2),
        "network_ports": hosts * ports if ports else None,
    }
    return out


FORMULA = Formula(
    id=FORMULA_ID,
    version=VERSION,
    name="Sizing cụm server ảo hoá",
    owner="Chưa phân công",
    description="Số server theo CPU và RAM cuối kỳ, đủ sức chạy khi số server cho phép bị hỏng.",
    rounding="Làm tròn lên số máy ảo của từng nhóm và số server. Các bước khác giữ phân số chính xác, chỉ làm tròn khi hiển thị.",
    sources=[SRC_RATIO, SRC_NUMA, SRC_HA, SRC_DIMM],
    input_model=ServerInput,
    run=run,
)
