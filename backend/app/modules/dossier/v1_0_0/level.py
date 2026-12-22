"""Security level of the system: which level applies, and how the proposal answers each requirement.

RELEASED: do not edit. Copy the package to a new version instead.
Clauses follow TCVN 14423:2026 (level 1 = clause 3, level 2 = clause 4, level 3 = clause 5) and give
the clause of the replaced TCVN 11930:2017 beside it, for dossiers approved under the old rules.
Clauses 6 and 7 (levels 4 and 5) have not been worked through, so those levels show the level 3 table.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

DECREE_SOURCE = "https://chinhphu.vn/?pageid=27160&docid=219243"
STANDARD_SOURCE = "https://tieuchuan.vsqi.gov.vn/tieuchuan/view?sohieu=TCVN+14423%3A2026"
REVIEWED_LEVELS = (1, 2, 3)

# criterion: (level, wording, article of Decree 331/2026/NĐ-CP)
CRITERIA: dict[str, tuple[int, str, str]] = {
    "internal_public": (1, "Phục vụ nội bộ, chỉ xử lý thông tin công cộng", "Điều 11"),
    "internal_private": (2, "Phục vụ nội bộ, có thông tin riêng hoặc thông tin cá nhân", "Điều 12"),
    "online_small": (2, "Dịch vụ trực tuyến, dưới 100.000 người có dữ liệu cá nhân cơ bản và dưới 10.000 người có dữ liệu nhạy cảm", "Điều 12"),
    "infra_one": (2, "Hạ tầng dùng cho một cơ quan, tổ chức", "Điều 12"),
    "admin_procedures": (3, "Hệ thống giải quyết thủ tục hành chính", "Điều 13"),
    "conditional_business": (3, "Dịch vụ trực tuyến thuộc ngành nghề kinh doanh có điều kiện", "Điều 13"),
    "online_large": (3, "Dịch vụ trực tuyến, từ 100.000 người có dữ liệu cá nhân cơ bản hoặc từ 10.000 người có dữ liệu nhạy cảm", "Điều 13"),
    "infra_province": (3, "Hạ tầng dùng cho một bộ, ngành, tỉnh", "Điều 13"),
    "secret": (3, "Có bí mật nhà nước, bị phá hoại sẽ tổn hại an ninh quốc gia", "Điều 13"),
    "infra_national": (4, "Hệ thống quốc gia phục vụ Chính phủ điện tử, vận hành 24/7", "Điều 14"),
    "secret_serious": (4, "Có bí mật nhà nước, bị phá hoại sẽ tổn hại nghiêm trọng an ninh quốc gia", "Điều 14"),
    "infra_international": (5, "Hạ tầng kết nối quốc tế hoặc kho dữ liệu quốc gia đặc biệt quan trọng", "Điều 15"),
    "secret_critical": (5, "Có bí mật nhà nước, bị phá hoại sẽ tổn hại đặc biệt nghiêm trọng an ninh quốc gia", "Điều 15"),
}

# solution: (name, first level that requires it)
SOLUTIONS: dict[str, tuple[str, int]] = {
    "waf": ("WAF, cân bằng tải", 2),
    "ddos": ("Chống DDoS", 3),
    "siem": ("SIEM, giám sát tập trung", 3),
    "pam": ("PAM, quản lý tài khoản đặc quyền", 3),
    "mfa": ("Xác thực 2 yếu tố", 1),
    "edr": ("Chống mã độc, EDR", 1),
    "dbf": ("Tường lửa cơ sở dữ liệu", 3),
    "dlp": ("Chống thất thoát dữ liệu", 3),
    "scan": ("Rà quét lỗ hổng", 1),
    "patch": ("Quản lý bản vá", 3),
    "nms": ("Giám sát hạ tầng (NMS)", 3),
}

DONE, ADD, OUTSIDE, ADVISED = "Đã có trong hồ sơ", "Bổ sung", "Ngoài phạm vi", "Khuyến nghị"
OPTIONAL, MISSING = "Không bắt buộc ở cấp này", "Chưa có, cần bổ sung"


def required(level: int) -> list[str]:
    return [key for key, (_, first) in SOLUTIONS.items() if level >= first]


def suggested_level(criteria: list[str]) -> int | None:
    """A system that meets several criteria takes the highest level (Article 8)."""
    return max((CRITERIA[c][0] for c in criteria), default=None)


def compliance(level: int, chosen: list[str], cloud: dict[str, Any], sites: list[dict[str, Any]], show: Callable[[Any], str]) -> list[dict[str, Any]]:
    """Rows of the requirement table. `cloud` and `onprem` hold the wording of each kind of offer."""
    s, p, b = cloud["services"], cloud["protection"], cloud["backup"]
    fws = [f for f in cloud["firewalls"] if f["site"] == "dc"]
    dc = sites[0]
    chapter = {1: "3", 2: "4"}.get(level, "5")
    provider = "NCC cloud đề xuất hãng"
    team = "Đơn vị đầu tư"
    rows: list[dict[str, Any]] = []

    def row(key: str | None, name: str, clause: str, old: str, plan: tuple[str, str], scale: tuple[str, str], by: tuple[str, str], state: str = DONE, first: int = 1) -> None:
        if key:
            first = SOLUTIONS[key][1]
            state = DONE if key in chosen else MISSING if level >= first else OPTIONAL
        elif level < first:
            state = OPTIONAL
        clauses = "; ".join(f"{chapter}.{c}" for c in clause.split("; ")) if level >= first else f"Cấp {first} trở lên"
        rows.append(
            {
                "name": name,
                "clause": clauses,
                "old_clause": old if level == 3 else "",
                "state": state,
                "cloud": {"plan": plan[0], "scale": scale[0], "by": by[0]},
                "onprem": {"plan": plan[1], "scale": scale[1], "by": by[1]},
            }
        )

    fw_need = show(round(max(f["need_gbps"] for f in fws), 1))
    row(None, "Tường lửa tích hợp phòng chống xâm nhập", "12.2.2", "7.2.1.1; 7.2.1.5; 7.2.1.6",
        ("2 lớp, mỗi lớp một cặp HA: biên và nội bộ; IPS, chống mã độc, lọc ứng dụng", "2 lớp, mỗi lớp một cặp thiết bị HA: biên và nội bộ; IPS, chống mã độc, lọc ứng dụng"),
        (f"{sum(f['count'] for f in fws)} × FortiGate-{fws[0]['model']} (tham chiếu); tải kiểm tra {fw_need} Gbps", f"{dc['firewalls']} thiết bị; tải kiểm tra {fw_need} Gbps"),
        ("Đơn vị đầu tư license; NCC cấp máy ảo", team))
    row("ddos", "Phòng, chống tấn công từ chối dịch vụ (DDoS)", "12.2.2", "7.2.1.1",
        ("Lọc tại mạng nhà mạng/NCC, luôn bật, L3/L4/L7", "Thuê nhà mạng lọc trước khi vào kênh Internet; WAF tại chỗ chặn lớp ứng dụng"),
        (f"Hấp thụ ≥ {show(p['ddos_gbps'])} Gbps; lưu lượng sạch {show(p['clean_gbps'])} Gbps",) * 2, ("NCC cloud", "Nhà mạng"))
    row(None, "Thiết bị mạng chính chạy cặp dự phòng", "12.2.2", "7.2.1.1",
        ("Hạ tầng vật lý của NCC chạy dự phòng nóng; mạng quản trị tách riêng", "Switch lõi, SAN, WAN đều chạy cặp; mạng quản trị tách riêng"),
        ("Cam kết dự phòng lõi; ≥ 25 Gbps mỗi host", f"{dc['leaves']} switch leaf/lõi, {dc['spines']} spine, {dc['oob']} switch quản trị"), ("NCC cloud", team), ADD)
    rows[-1]["onprem"]["state"] = DONE  # the parts list already has the pairs; a cloud provider has to commit to them
    row(None, "Phân vùng mạng", "12.2.2", "7.2.1.1",
        ("Tách vùng biên, DMZ, máy chủ, CSDL, quản trị",) * 2, ("Xem sheet mô hình",) * 2, ("NCC cloud, đơn vị", team))
    row(None, "Kiểm soát truy cập lớp mạng (NAC)", "12.2.2", "7.2.1.1",
        ("Trên cloud: mặc định chặn, chỉ quản trị qua VPN và PAM. NAC đặt tại mạng LAN cơ quan", "NAC đặt tại mạng LAN cơ quan; trong DC khóa cổng không dùng"),
        (f"Máy trạm quản trị: {s['admin_pcs']}",) * 2, ("Đơn vị (mạng LAN cơ quan)",) * 2, OUTSIDE, 3)
    log_time = "≥ 3 tháng" if level >= 3 else "≥ 1 tháng" if level == 2 else "theo quy định của đơn vị"
    row("siem", "Quản lý nhật ký, phân tích sự kiện (SIEM)", "8.2.1; 13.2.1", "7.2.1.4; 7.2.2.3; 7.2.3.3",
        (f"Thu log tập trung mọi máy, tường lửa, WAF, ứng dụng; lưu trực tuyến {log_time}",) * 2, (f"{s['targets']} nguồn log; {show(s['eps'])} EPS",) * 2, (provider, team))
    row("edr", "Phòng chống mã độc" + (", EDR" if level >= 3 else ""), "10.2.1; 10.2.4" if level >= 3 else "10.2.1", "7.2.2.5",
        ("Cài trên mọi máy chủ và máy quản trị, quản lý tập trung, tự cập nhật" + (", kết nối SIEM" if "siem" in chosen else ""),) * 2,
        (f"{s['machines']} máy chủ; {s['admin_pcs']} máy quản trị",) * 2, (provider, team))
    row("scan", "Rà quét lỗ hổng bảo mật", "7.2.1", "7.2.2.4",
        (f"Rà quét hạ tầng, hệ điều hành, CSDL, ứng dụng web, tối thiểu {'6 tháng' if level >= 3 else 'mỗi năm'} một lần",) * 2,
        (f"{s['targets']} IP; {p['domains']} ứng dụng web",) * 2, (provider, team))
    row("patch", "Máy chủ quản lý bản vá tập trung", "7.2.2", "7.2.2.4",
        ("Kho bản vá nội bộ, thử trước khi vá hệ thống quan trọng",) * 2, (f"{s['machines']} máy chủ",) * 2, (provider, team))
    row("mfa", "Xác thực đa yếu tố", "6.2.2; 6.2.4" if level >= 3 else "6.2.4", "7.2.2.1; 7.2.3.1",
        ("Cho tài khoản quản trị và mọi truy cập từ bên ngoài",) * 2, (f"{s['admins']} tài khoản quản trị",) * 2, (provider, team))
    row("pam", "Quản lý tài khoản đặc quyền (PAM)", "6.2.1; 6.2.3", "7.2.1.7; 7.2.2.2; 7.2.3.2",
        ("Ghi phiên quản trị, cấp quyền theo phiên, két mật khẩu",) * 2, (f"{s['admins']} quản trị viên; {s['targets']} máy đích",) * 2, (provider, team))
    row("nms", "Giám sát hạ tầng tập trung (NMS)", "12.2.2; 13.2.1", "7.2.1.1",
        ("Giám sát CPU, RAM, ổ đĩa, mạng, dịch vụ; cảnh báo",) * 2, (f"{s['monitored']} đối tượng giám sát",) * 2, (provider, team))
    row("waf", "Tường lửa ứng dụng web, cân bằng tải (WAF, ADC)", "12.2.2", "7.2.1.1; 7.2.3.6",
        ("WAF và cân bằng tải trước DMZ, HA; chống OWASP Top 10, bot", "Cặp thiết bị WAF, cân bằng tải trước DMZ; chống OWASP Top 10, bot"),
        (f"{show(p['waf_gbps'])} Gbps HTTPS; {show(p['waf_rps'])} yêu cầu/giây; {p['domains']} ứng dụng",) * 2, ("NCC cloud", team))
    row(None, "An ninh thư điện tử, lọc tên miền độc hại", "9.2.1; 9.2.2", "7.2.1.6",
        ("Thư thông báo đi qua cổng chuyển tiếp có lọc mã độc; dùng hệ thống thư công vụ hiện có; DNS có lọc tên miền độc hại",) * 2,
        ("1 cổng chuyển tiếp SMTP (HA)",) * 2, ("Đơn vị / NCC cloud", team), ADVISED)
    row("dbf", "Tường lửa cơ sở dữ liệu (DBF)", "12.2.2", "7.2.1.1",
        ("Giám sát, chặn truy vấn bất thường, ghi nhật ký truy cập CSDL",) * 2, (f"{s['databases']} máy chủ CSDL",) * 2, (provider, team))
    row("dlp", "Phòng, chống thất thoát dữ liệu (DLP)", "12.2.2", "7.2.1.1",
        ("Agent trên máy chủ chứa dữ liệu nhạy cảm và máy quản trị; DLP mạng trên tường lửa biên",) * 2, (f"{s['dlp_licenses']} license",) * 2, (provider, team))
    copies = b["offsite_gb"]
    row(None, "Sao lưu, bản sao tách biệt" + (" theo quy tắc 3-2-1" if level >= 3 else ""), "11.2.3; 11.2.4" if level >= 3 else "11.2.4" if level == 2 else "11.2.2", "7.2.4.3",
        ("Sao lưu tập trung tự động; kho không sửa xoá được; bản sao thứ hai ở nơi khác, tách tài khoản quản trị; mã hóa dữ liệu quan trọng",) * 2,
        (f"{s['machines']} máy ảo; {s['databases']} CSDL; bản sao cách biệt {show(copies)} GB",) * 2, (provider, team), DONE if copies or level == 1 else MISSING)
    row(None, "Đồng bộ thời gian (NTP)", "8.2.1", "7.2.1.4; 7.2.2.3",
        ("Nguồn thời gian chung cho mọi máy, tường lửa, SIEM",) * 2, ("2 máy chủ NTP",) * 2, ("NCC cloud", team))
    row(None, "Xóa sạch dữ liệu khi thu hồi, chuyển giao", "2.2.3", "7.2.2.6",
        ("Xóa an toàn, có biên bản khi trả máy chủ, ổ đĩa", "Xóa an toàn, có biên bản; giữ lại ổ cứng hỏng khi bảo hành"), ("Toàn bộ tài nguyên", "Toàn bộ ổ đĩa"), ("NCC cloud (ghi vào hợp đồng)", team), ADD)
    row(None, "Kiểm thử xâm nhập định kỳ", "18.2.1", "", ("Thuê đơn vị độc lập, có kế hoạch khắc phục",) * 2, (f"{p['domains']} ứng dụng web",) * 2, ("Đơn vị thuê ngoài",) * 2, ADD, 3)
    return rows
