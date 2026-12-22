import pytest
from pydantic import ValidationError

import app.modules  # noqa: F401  registers the formulas
from app.core.engine import get_formula

FORMULA = get_formula("server.virtualization", "1.0.0")

# Change this only together with a decision to replace a version nobody has used yet.
RELEASED_CHECKSUM = "b3a5b505acafab6dc802b9b90bbd5de83cb93e61d65c28f723ae2eb5c898f68f"


def size(**changes):
    data = {
        "workloads": [{"name": "Ứng dụng", "vm_count": 100, "vcpu_per_vm": 4, "ram_gb_per_vm": 16, "vcpu_per_core": 4}],
        "growth_pct_per_year": 10,
        "sockets": 2,
        "cores_per_socket": 32,
        "dimms_per_socket": 8,
        "dimm_gb": 64,
    } | changes
    return FORMULA.run(FORMULA.input_model(**data))


def group(**changes):
    return {"name": "Nhóm", "vm_count": 10, "vcpu_per_vm": 4, "ram_gb_per_vm": 16, "vcpu_per_core": 1} | changes


def codes(findings):
    return {f.code for f in findings}


def status(outcome, code):
    return next(c.status for c in outcome.checks if c.code == code)


def test_released_formula_is_unchanged():
    assert FORMULA.checksum == RELEASED_CHECKSUM, "Add a new formula version instead of editing a released one"


def test_tc01_reference_case():
    # 100 × 1,1³ = 133,1 → 134 VM; 536 vCPU ÷ 4 = 134 core; 134 × 16 × 1,01 = 2165,44 GB
    # 134 ÷ (62 × 0,8) = 2,70 → 3; 2165,44 ÷ (992 × 0,8) = 2,73 → 3; +1 = 4
    r = size().results
    assert (r["total_vms"], r["total_vcpu"], r["required_cores"], r["required_ram_gb"]) == (134, 536, 134, 2165.44)
    assert (r["hosts_by_cpu"], r["hosts_by_ram"], r["minimum_hosts"], r["recommended_hosts"]) == (3, 3, 4, 4)
    assert r["cpu_load_failed_pct"] == 72.0  # 134 ÷ (3 × 62)
    assert r["ram_load_failed_pct"] == 72.8  # 2165,44 ÷ (3 × 992)
    assert r["vcpu_per_core_failed"] == 2.79  # 536 ÷ (3 × 64)


def test_tc02_no_float_rounding_error():
    assert 100 * 1.1 > 110  # what a float calculation would round up to 111
    assert size(horizon_years=1).results["total_vms"] == 110


def test_tc03_mixed_groups_keep_their_own_ratio():
    # DB: 10 × 16 ÷ 1 = 160 core, 10 × 128 = 1280 GB; Web: 40 × 4 ÷ 4 = 40 core, 40 × 8 = 320 GB
    r = size(
        workloads=[
            group(name="DB", vcpu_per_vm=16, ram_gb_per_vm=128),
            group(name="Web", vm_count=40, ram_gb_per_vm=8, vcpu_per_core=4),
        ],
        growth_pct_per_year=0,
        vm_ram_overhead_pct=0,
    ).results
    assert (r["required_cores"], r["required_ram_gb"]) == (200, 1600)
    assert (r["hosts_by_cpu"], r["hosts_by_ram"], r["minimum_hosts"]) == (5, 3, 6)  # 200 ÷ 49,6 = 4,03 → 5
    assert r["limiting_resource"] == "cpu"


def test_tc04_ram_bound():
    # 50 × 64 = 3200 GB ÷ 793,6 = 4,03 → 5; 50 × 2 ÷ 4 = 25 core → 1
    r = size(
        workloads=[group(vm_count=50, vcpu_per_vm=2, ram_gb_per_vm=64, vcpu_per_core=4)],
        growth_pct_per_year=0,
        vm_ram_overhead_pct=0,
    ).results
    assert (r["hosts_by_cpu"], r["hosts_by_ram"], r["minimum_hosts"], r["limiting_resource"]) == (1, 5, 6, "ram")


@pytest.mark.parametrize(("cores", "hosts"), [(80, 2), (81, 3)])
def test_tc05_exact_capacity_boundary(cores, hosts):
    # One host offers 50 × 0,8 = 40 core: exactly full must not add a host, one more core must.
    r = size(
        workloads=[group(vm_count=cores, vcpu_per_vm=1, ram_gb_per_vm=1)],
        growth_pct_per_year=0, hypervisor_cores=14, host_failures=0,
    ).results
    assert (r["hosts_by_cpu"], r["minimum_hosts"]) == (hosts, hosts)


@pytest.mark.parametrize(("failures", "hosts"), [(0, 3), (1, 4), (2, 5)])
def test_tc06_host_failures(failures, hosts):
    out = size(host_failures=failures)
    assert out.results["minimum_hosts"] == hosts
    assert ("NO_HOST_REDUNDANCY" in codes(out.warnings)) == (failures == 0)


def test_tc07_chosen_hosts_too_few_is_blocking():
    out = size(chosen_hosts=2)
    assert {"CPU_INSUFFICIENT_AFTER_FAILURE", "RAM_INSUFFICIENT_AFTER_FAILURE"} <= codes(out.errors)
    assert status(out, "RAM_AFTER_FAILURE") == "fail"


def test_tc08_chosen_hosts_above_target_is_a_warning():
    # 2 hosts left: 200 ÷ 124 is too much; with 3 left and target 70 %, 72 % is only a warning
    out = size(chosen_hosts=4, cpu_target_pct=70, ram_target_pct=70)
    assert not out.errors
    assert {"CPU_ABOVE_TARGET", "RAM_ABOVE_TARGET"} <= codes(out.warnings)


def test_tc09_no_surviving_host():
    out = size(chosen_hosts=1)
    assert codes(out.errors) == {"NO_SURVIVING_HOST"} and out.results is None


@pytest.mark.parametrize(
    ("vcpu", "errors", "warnings"),
    [(32, set(), set()), (33, set(), {"VM_SPANS_NUMA_CPU"}), (64, set(), {"VM_SPANS_NUMA_CPU"}), (65, {"VM_WIDER_THAN_HOST"}, set())],
)
def test_tc10_vm_cpu_against_socket_and_host(vcpu, errors, warnings):
    out = size(workloads=[group(vm_count=1, vcpu_per_vm=vcpu)])
    assert codes(out.errors) == errors
    assert codes(out.warnings) == warnings


@pytest.mark.parametrize(
    ("ram", "errors", "warnings"),
    [(512, set(), set()), (513, set(), {"VM_SPANS_NUMA_RAM"}), (992, set(), {"VM_SPANS_NUMA_RAM"}), (993, {"VM_RAM_EXCEEDS_HOST"}, set())],
)
def test_tc11_vm_ram_against_socket_and_host(ram, errors, warnings):
    out = size(workloads=[group(vm_count=1, ram_gb_per_vm=ram)], vm_ram_overhead_pct=0, ram_target_pct=100, growth_pct_per_year=0)
    assert codes(out.errors) == errors
    assert codes(out.warnings) == warnings


def test_tc12_memory_population():
    assert status(size(), "DIMM_BALANCE") == "not_evaluated"
    assert status(size(memory_channels_per_socket=8, dimm_slots_per_socket=16), "DIMM_BALANCE") == "pass"
    assert "DIMM_UNBALANCED" in codes(size(memory_channels_per_socket=12).warnings)
    assert "DIMM_SLOTS_EXCEEDED" in codes(size(dimm_slots_per_socket=6).errors)


def test_tc13_network():
    # 4 hosts, 3 left: 60 ÷ 3 = 20 Gbps each; two 25G ports leave 25 Gbps after one port fails
    ok = size(nic_ports=2, nic_speed_gbps=25, peak_network_gbps=60)
    assert status(ok, "NIC_BANDWIDTH") == "pass" and ok.results["network_ports"] == 8
    assert "NIC_BANDWIDTH_LOW" in codes(size(nic_ports=2, nic_speed_gbps=10, peak_network_gbps=60).warnings)
    assert "NIC_SINGLE_PORT" in codes(size(nic_ports=1).warnings)


def test_tc14_overcommit_threshold():
    assert "CPU_OVERCOMMIT" in codes(size(max_vcpu_per_core=2).warnings)
    assert "CPU_OVERCOMMIT" not in codes(size().warnings)


def test_tc15_every_default_is_reported():
    out = size(workloads=[group(vcpu_per_core=None)])
    assert {a.field for a in out.assumptions} == {
        "horizon_years", "cpu_target_pct", "ram_target_pct", "hypervisor_cores", "hypervisor_ram_gb",
        "vm_ram_overhead_pct", "host_failures", "min_hosts", "max_vcpu_per_core", "workloads.0.vcpu_per_core",
    }
    assert out.normalized_input["cpu_target_pct"] == 80
    assert "cpu_target_pct" not in {a.field for a in size(cpu_target_pct=80).assumptions}


def test_tc16_hypervisor_uses_whole_host():
    assert codes(size(hypervisor_cores=64, hypervisor_ram_gb=1024).errors) >= {"HOST_CPU_EXHAUSTED", "HOST_RAM_EXHAUSTED"}


@pytest.mark.parametrize(
    "bad", [{"workloads": []}, {"growth_pct_per_year": -1}, {"cpu_target_pct": 0}, {"cpu_target_pct": 101}, {"unknown": 1}]
)
def test_tc17_invalid_input(bad):
    with pytest.raises(ValidationError):
        size(**bad)


def test_tc18_normalized_input_reproduces_the_result():
    first = size(chosen_hosts=5)
    again = FORMULA.run(FORMULA.input_model(**first.normalized_input))
    assert again.results == first.results and again.trace == first.trace
