"""Input of the sizing dossier: server groups per work item, traffic, and assumptions that can be overridden."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.dossier.v1_0_0.level import CRITERIA, SOLUTIONS, required

Zone = Literal["dmz", "app", "db", "sto", "ai", "mgmt"]
Storage = Literal["block_ssd", "block_hdd", "object"]
Site = Literal["dc", "dr"]

ZONES: dict[str, tuple[str, str]] = {
    # zone: (text in the "Vùng" column, prefix of the machine code)
    "dmz": ("DMZ", "DMZ"),
    "app": ("APP", "APP"),
    "db": ("DB", "DB"),
    "sto": ("Lưu trữ", "STO"),
    "ai": ("AI", "AI"),
    "mgmt": ("QT", "QT"),
}
STORAGES: dict[str, str] = {"block_ssd": "Block SSD", "block_hdd": "Block HDD", "object": "Object (S3)"}

GUESS = "Ước lượng ban đầu, chưa có nguồn từ hãng. Cần người phụ trách xác nhận."
SAMPLE = "Theo cách tính trong hồ sơ sizing mẫu của đơn vị."

# field: (value, unit, label, rationale, section on the form)
DEFAULTS: dict[str, tuple[float, str, str, str, str]] = {
    "traffic_growth": (1.3, "lần", "Dự phòng tăng trưởng, đột biến", SAMPLE, "traffic"),
    "isp_count": (2, "kênh", "Số kênh Internet, khác nhà mạng", SAMPLE, "traffic"),
    "private_links": (2, "kênh", "Số tuyến mạng truyền số liệu chuyên dùng", SAMPLE, "traffic"),
    "private_share_pct": (20, "%", "Phần tải đi qua mạng chuyên dùng", GUESS, "traffic"),
    "dr_load_ratio": (0.5, "lần", "Tải tại DR so với DC1", SAMPLE, "traffic"),
    "change_pct_per_day": (2, "%", "Dữ liệu thay đổi mỗi ngày", SAMPLE, "traffic"),
    "replication_peak": (3, "lần", "Hệ số giờ cao điểm khi nhân bản", SAMPLE, "traffic"),
    "requests_per_user": (1, "req/s", "Yêu cầu mỗi giây của một người dùng", SAMPLE, "security"),
    "internal_fw_factor": (1, "lần", "Tải tường lửa nội bộ so với lớp biên", "Coi mọi lưu lượng vào đều đi qua cả hai lớp.", "security"),
    "domains_per_item": (3, "tên miền", "Số tên miền, API mỗi hạng mục", GUESS, "security"),
    "admins": (50, "người", "Số quản trị viên", GUESS, "security"),
    "admin_pcs": (20, "máy", "Số máy trạm quản trị", SAMPLE, "security"),
    "eps_per_machine": (40, "EPS", "Sự kiện log mỗi giây của một máy", SAMPLE, "security"),
    "target_margin": (1.15, "lần", "Đối tượng giám sát so với số máy", "Thêm tường lửa, WAF và dịch vụ ATTT ngoài các máy ảo.", "security"),
    "dlp_spare_pct": (10, "%", "Dự phòng license DLP", SAMPLE, "security"),
    "backup_factor": (1.5, "lần", "Kho sao lưu so với dữ liệu", "Một bản đầy đủ và 30 ngày gia tăng, theo hồ sơ mẫu.", "backup"),
    "growth_pct": (30, "%", "Dự phòng tăng trưởng hết vòng đời", "Phần cứng mua một lần nên phải chừa sẵn. Chưa có số đo tăng trưởng.", "onprem"),
    "warranty_years": (5, "năm", "Thời hạn bảo hành, license", "Hồ sơ mẫu dùng gói 5 năm.", "onprem"),
    "host_cores": (64, "core", "Core mỗi server (2 CPU)", GUESS, "onprem"),
    "host_ram_gb": (1024, "GB", "RAM mỗi server", GUESS, "onprem"),
    "app_vcpu_per_core": (3, "vCPU/core", "vCPU trên core, máy ứng dụng", GUESS, "onprem"),
    "db_vcpu_per_core": (1, "vCPU/core", "vCPU trên core, máy CSDL và AI", "VMware khuyên bắt đầu từ 1:1 cho tải nhạy với độ trễ.", "onprem"),
    "gpu_vcpu_per_core": (2, "vCPU/core", "vCPU trên core, máy có GPU", "Coi mỗi vCPU là một luồng của core vật lý.", "onprem"),
    "load_target_pct": (80, "%", "Tải CPU, RAM tối đa khi hỏng một server", GUESS, "onprem"),
    "spare_hosts": (1, "server", "Server dự phòng mỗi cụm", "Đủ sức chạy khi hỏng một server.", "onprem"),
    "gpus_per_host": (4, "GPU", "GPU tối đa mỗi server", "Tùy kích thước, điện và tản nhiệt của card.", "onprem"),
    "ssd_tb": (7.68, "TB", "Dung lượng mỗi ổ SSD", GUESS, "onprem"),
    "hdd_tb": (16, "TB", "Dung lượng mỗi ổ HDD", GUESS, "onprem"),
    "fill_target_pct": (80, "%", "Mức đầy tối đa của storage", GUESS, "onprem"),
    "raid_pct": (75, "%", "Dung lượng còn lại sau RAID 6", "6 ổ dữ liệu trên 8 ổ.", "onprem"),
    "ec_pct": (66, "%", "Dung lượng còn lại sau erasure coding", "8 phần dữ liệu trên 12 phần.", "onprem"),
    "server_ports": (4, "cổng", "Cổng mạng mỗi server", GUESS, "onprem"),
    "server_port_gbps": (25, "Gbps", "Tốc độ cổng server", "Mẫu cloud yêu cầu ít nhất 25 Gbps mỗi host.", "onprem"),
    "uplinks": (2, "đường", "Đường nối sang mạng hiện có", GUESS, "onprem"),
    "firewall_load_pct": (70, "%", "Tải tối đa của tường lửa phần cứng", GUESS, "onprem"),
    "spare_parts_pct": (10, "%", "Dự phòng module quang, dây nhảy", GUESS, "onprem"),
    "rack_kw": (8, "kW", "Công suất tối đa mỗi rack", GUESS, "onprem"),
}

LEGAL_BASIS = "Nghị định 331/2026/NĐ-CP về bảo vệ an ninh mạng đối với hệ thống thông tin; TCVN 14423:2026 (thay thế TCVN 11930:2017)."

Positive = Annotated[float, Field(gt=0, le=1_000_000)]
Percent = Annotated[float, Field(gt=0, le=100)]
Count = Annotated[int, Field(ge=1, le=100_000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ServerGroup(Strict):
    """Identical machines. No vCPU and no RAM means a capacity-only row, such as an object store."""

    zone: Zone
    name: str = Field(min_length=1, max_length=160)
    function: str = Field(default="", max_length=200)
    count: int = Field(default=1, ge=1, le=500)
    vcpu: int = Field(default=0, ge=0, le=1024)
    ram_gb: int = Field(default=0, ge=0, le=65_536)
    gpu: str = Field(default="", max_length=80)
    os_gb: int = Field(default=0, ge=0, le=100_000)
    data_gb: int = Field(default=0, ge=0, le=100_000_000)
    storage: Storage = "block_ssd"
    proposed: bool = False
    database: bool = False
    k8s: bool = False
    backup: bool = False
    note: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def whole_machine_or_capacity(self):
        if (self.vcpu > 0) != (self.ram_gb > 0):
            raise ValueError("Nhập cả vCPU và RAM, hoặc để trống cả hai nếu chỉ là kho dung lượng")
        if self.vcpu == 0 and self.gpu:
            raise ValueError("Dòng có GPU phải có vCPU và RAM")
        if self.vcpu == 0 and self.data_gb == 0:
            raise ValueError("Dòng chưa có vCPU, RAM hay dung lượng")
        return self


class Item(Strict):
    code: str = Field(min_length=1, max_length=25, pattern=r"^[^\[\]:*?/\\']+$")
    name: str = Field(min_length=1, max_length=160)
    site: Site = "dc"
    groups: list[ServerGroup] = Field(min_length=1, max_length=200)


class Traffic(Strict):
    """A user row is concurrent users × Mbps each; a request row is requests per second × KB each."""

    name: str = Field(min_length=1, max_length=120)
    kind: Literal["users", "requests"] = "users"
    basis: str = Field(default="", max_length=200)
    quantity: float = Field(gt=0, le=1_000_000_000)
    size: float = Field(gt=0, le=1_000_000)
    note: str = Field(default="", max_length=200)


class Assumptions(Strict):
    """Fields left empty use DEFAULTS and are reported as assumptions."""

    traffic_growth: float | None = Field(default=None, ge=1, le=20)
    isp_count: int | None = Field(default=None, ge=1, le=8)
    private_links: int | None = Field(default=None, ge=0, le=8)
    private_share_pct: float | None = Field(default=None, ge=0, le=100)
    dr_load_ratio: float | None = Field(default=None, ge=0, le=1)
    change_pct_per_day: float | None = Field(default=None, ge=0, le=100)
    replication_peak: float | None = Field(default=None, ge=1, le=24)
    requests_per_user: float | None = Field(default=None, ge=0, le=1000)
    internal_fw_factor: float | None = Field(default=None, ge=0, le=20)
    domains_per_item: int | None = Field(default=None, ge=1, le=100)
    admins: Count | None = None
    admin_pcs: int | None = Field(default=None, ge=0, le=100_000)
    eps_per_machine: Positive | None = None
    target_margin: float | None = Field(default=None, ge=1, le=10)
    dlp_spare_pct: float | None = Field(default=None, ge=0, le=100)
    backup_factor: float | None = Field(default=None, ge=0, le=20)
    growth_pct: float | None = Field(default=None, ge=0, le=500)
    warranty_years: int | None = Field(default=None, ge=1, le=10)
    host_cores: int | None = Field(default=None, ge=8, le=512)
    host_ram_gb: int | None = Field(default=None, ge=64, le=16_384)
    app_vcpu_per_core: float | None = Field(default=None, ge=0.5, le=20)
    db_vcpu_per_core: float | None = Field(default=None, ge=0.5, le=20)
    gpu_vcpu_per_core: float | None = Field(default=None, ge=0.5, le=20)
    load_target_pct: Percent | None = None
    spare_hosts: int | None = Field(default=None, ge=0, le=8)
    gpus_per_host: int | None = Field(default=None, ge=1, le=16)
    ssd_tb: float | None = Field(default=None, gt=0, le=1000)
    hdd_tb: float | None = Field(default=None, gt=0, le=1000)
    fill_target_pct: Percent | None = None
    raid_pct: Percent | None = None
    ec_pct: Percent | None = None
    server_ports: Literal[2, 4, 6, 8] | None = None
    server_port_gbps: Literal[10, 25, 100] | None = None
    uplinks: int | None = Field(default=None, ge=0, le=64)
    firewall_load_pct: Percent | None = None
    spare_parts_pct: float | None = Field(default=None, ge=0, le=100)
    rack_kw: float | None = Field(default=None, ge=1, le=200)


class Chosen(Strict):
    """Values the engineer sets instead of the computed proposal. Bandwidths are per link."""

    internet_gbps: Positive | None = None
    private_gbps: Positive | None = None
    dr_internet_gbps: Positive | None = None
    replication_gbps: Positive | None = None
    waf_gbps: Positive | None = None
    waf_rps: Count | None = None
    domains: Count | None = None
    eps: Count | None = None
    firewall_dc: Literal["VM08", "VM16", "VM32"] | None = None
    firewall_dr: Literal["VM08", "VM16", "VM32"] | None = None


class Dossier(Strict):
    title: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=500)
    level: int = Field(default=3, ge=1, le=5)
    criteria: list[Literal[*CRITERIA]] = Field(default_factory=list, max_length=len(CRITERIA))
    solutions: list[Literal[*SOLUTIONS]] | None = None
    legal_basis: str = Field(default=LEGAL_BASIS, max_length=500)
    items: list[Item] = Field(min_length=1, max_length=30)
    traffic: list[Traffic] = Field(default_factory=list, max_length=60)
    offsite_copy: bool = True
    storage_design: Literal["fc", "ip", "hci"] = "fc"
    facility: Literal["none", "rack", "full"] = "rack"
    security_machines: bool = True
    assumptions: Assumptions = Field(default_factory=Assumptions)
    chosen: Chosen = Field(default_factory=Chosen)

    @property
    def active_solutions(self) -> list[str]:
        """What the engineer picked, or else what the level requires."""
        return required(self.level) if self.solutions is None else [key for key in SOLUTIONS if key in self.solutions]

    @model_validator(mode="after")
    def consistent(self):
        codes = [i.code.casefold() for i in self.items]
        if len(set(codes)) != len(codes):
            raise ValueError("Mã hạng mục bị trùng")
        if all(i.site == "dr" for i in self.items):
            raise ValueError("Cần ít nhất một hạng mục đặt tại DC1")
        if sum(g.count for i in self.items for g in i.groups) > 5000:
            raise ValueError("Tối đa 5.000 dòng máy trong một hồ sơ")
        return self
