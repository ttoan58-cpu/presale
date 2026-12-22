"""Dossier formula, workbook and reader, on made-up data only."""

import copy
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from importlib.resources import files
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from pydantic import ValidationError

from app.core.engine import get_formula
from app.modules.dossier.v1_0_0.inputs import Dossier
from app.reporting.dossier import diagrams, scene, workbook
from app.reporting.dossier.reader import UnreadableWorkbook, read_workbook

EXAMPLE = json.loads((files("app") / "assets" / "example.json").read_text("utf-8"))


def example(dr=False, **changes):
    data = copy.deepcopy(EXAMPLE) | changes
    if dr:
        data["items"] += [copy.deepcopy(i) | {"code": f"{i['code']}-DR", "site": "dr"} for i in EXAMPLE["items"]]
    return data


def calculate(data):
    return get_formula("dossier.infrastructure").run(Dossier(**data))


def one(**group):
    group = {"zone": "app", "name": "Máy chủ", "vcpu": 8, "ram_gb": 32, "os_gb": 100, "data_gb": 0} | group
    return {"title": "Thử", "items": [{"code": "A", "name": "A", "groups": [group]}]}


def codes(outcome):
    return {w.code for w in outcome.warnings}


def test_released_formula_is_unchanged():
    assert get_formula("dossier.infrastructure", "1.0.0").checksum == "05b73b4d1d477520b9c386570747b2a02b7dcce680beafddbb75d19e7d67a55e"


def test_totals_by_storage_type():
    items = calculate(EXAMPLE).results["items"]
    # 2×8 + 2×8 + 4×16 + 2×16 vCPU; object stores count as capacity, not as machines
    assert items[0]["totals"] | {"machines": 10, "vcpu": 128, "ram_gb": 576, "ssd_gb": 6600, "hdd_gb": 0, "s3_gb": 80000} == items[0]["totals"]
    assert items[1]["totals"]["hdd_gb"] == 20000


def test_bandwidth_follows_the_busy_hour():
    cloud = calculate(EXAMPLE).results["cloud"]
    # 4000×0,5 + 800×1,5 = 3200 Mbps, 300×40×8/1000 = 96 Mbps, × 1,3
    assert cloud["peak_gbps"] == pytest.approx(3.296)
    assert cloud["demand_gbps"] == pytest.approx(4.2848)


def test_hosts_by_hand():
    data = one(count=60, vcpu=8, ram_gb=32) | {"security_machines": False, "assumptions": {"growth_pct": 0}}
    site = calculate(data).results["onprem"][0]
    # 480 vCPU ÷ 3 = 160 cores ÷ (62 × 80%) = 3,2; 1920 × 1,01 GB ÷ (992 × 80%) = 2,4; one spare
    assert (site["hosts_by_cpu"], site["hosts_by_ram"], site["hosts"]) == (4, 3, 5)


@pytest.mark.parametrize(("criteria", "level", "expected"), [(["internal_public"], 1, 1), (["online_small", "admin_procedures"], 3, 3), (["infra_national"], 3, 4)])
def test_highest_criterion_sets_the_level(criteria, level, expected):
    outcome = calculate(example(criteria=criteria, level=level))
    assert outcome.results["suggested_level"] == expected
    assert ("LEVEL_TOO_LOW" in codes(outcome)) == (level < expected)


def test_level_decides_the_solutions():
    assert calculate(example(level=1, criteria=[])).results["solutions"] == ["mfa", "edr", "scan"]
    outcome = calculate(example(solutions=["waf"]))
    assert "SOLUTION_MISSING" in codes(outcome)
    assert not [p for p in outcome.results["onprem"][0]["parts"] if "SIEM" in p["name"]]
    assert "LEVEL_NOT_COVERED" in codes(calculate(example(level=4)))


def test_every_cable_has_its_ends():
    """The point of the parts list: optics and cords are never left to be found out on site."""
    for design in ("fc", "ip", "hci"):
        for site in calculate(example(dr=True, storage_design=design)).results["onprem"]:
            names = " ".join(p["name"] for p in site["parts"])
            assert all(word in names for word in ("Dây nhảy quang", "Module quang", "DAC", "PDU")), names
            assert all(p["qty"] > 0 for p in site["parts"])
            assert ("SAN" in names) == (design == "fc")


def test_same_input_gives_the_same_result():
    outcome = calculate(example(dr=True))
    again = get_formula(outcome.formula_id).run(Dossier(**outcome.normalized_input))
    assert again.results == outcome.results


@pytest.mark.parametrize("group", [{"vcpu": 8, "ram_gb": 0}, {"vcpu": 0, "ram_gb": 0}, {"vcpu": 0, "ram_gb": 0, "data_gb": 5, "gpu": "x"}, {"count": 0}, {"zone": "x"}])
def test_invalid_group(group):
    with pytest.raises(ValidationError):
        Dossier(**one(**group))


def test_dr_alone_or_repeated_code_is_refused():
    item = EXAMPLE["items"][0]
    for items in ([item | {"site": "dr"}], [item, item | {"code": item["code"].lower()}]):
        with pytest.raises(ValidationError):
            Dossier(**example(items=items))


@pytest.mark.parametrize("offer", ["cloud", "onprem"])
@pytest.mark.parametrize("dr", [False, True])
def test_workbook_formulas_agree_with_the_engine(tmp_path, monkeypatch, offer, dr):
    """Write every formula with a wrong stored result, let LibreOffice calculate, and compare."""
    soffice = shutil.which("soffice")
    if not soffice:
        pytest.skip("LibreOffice is not installed")
    outcome = calculate(example(dr=dr))
    expected = load_workbook(BytesIO(workbook.build(outcome, offer)), data_only=True)
    original = workbook.Sheet.calc
    monkeypatch.setattr(workbook.Sheet, "calc", lambda self, row, col, formula, value, *style: original(self, row, col, formula, -1, *style))
    source = tmp_path / "in.xlsx"
    source.write_bytes(workbook.build(outcome, offer))
    settings = tmp_path / "profile" / "user" / "registrymodifications.xcu"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Calc/Formula/Load">'
        '<prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value></prop></item></oor:items>'
    )
    subprocess.run([soffice, f"-env:UserInstallation=file://{tmp_path}/profile", "--headless", "--convert-to", "xlsx", "--outdir", tmp_path / "out", source], check=True, capture_output=True, timeout=120)
    actual = load_workbook(tmp_path / "out" / "in.xlsx", data_only=True)
    count = 0
    for sheet in load_workbook(source):
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    count += 1
                    want, got = (book[sheet.title][cell.coordinate].value for book in (expected, actual))
                    assert got == (pytest.approx(want, rel=1e-3) if isinstance(want, int | float) else want), f"{sheet.title}!{cell.coordinate} {cell.value}"
    assert count > 100


def test_workbook_can_be_read_back():
    outcome = calculate(EXAMPLE)
    back = read_workbook(workbook.build(outcome, "cloud"))
    assert not back["skipped"]
    again = calculate(example(items=back["items"], traffic=back["traffic"]))
    assert again.results["cloud"]["total"] == outcome.results["cloud"]["total"]
    assert again.results["cloud"]["backup"] == outcome.results["cloud"]["backup"]


def test_typed_text_never_becomes_a_formula():
    data = one(name='=HYPERLINK("http://x")', gpu="=1+1")
    book = load_workbook(BytesIO(workbook.build(calculate(data), "cloud")))
    cells = {c.value: c.data_type for row in book["A"] for c in row}
    assert cells['=HYPERLINK("http://x")'] == "s" and cells["=1+1"] == "s"


def test_sheet_names_do_not_collide():
    items = [EXAMPLE["items"][0] | {"code": c} for c in ("ATTT", "Tổng hợp", "History", "X" * 25)]
    assert len(load_workbook(BytesIO(workbook.build(calculate(example(items=items)), "cloud"))).sheetnames) == 6 + len(items)


def test_unreadable_uploads():
    for content in (b"", b"PK\x03\x04 not a workbook"):
        with pytest.raises(UnreadableWorkbook):
            read_workbook(content)
    empty = BytesIO()
    Workbook().save(empty)
    with pytest.raises(UnreadableWorkbook):
        read_workbook(empty.getvalue())


@pytest.mark.parametrize("offer", ["cloud", "onprem"])
def test_drawio_is_valid_and_escapes_text(offer):
    outcome = calculate(example(dr=True, title="<b>&\"'"))
    root = ET.fromstring(scene.drawio(list(diagrams.scenes(outcome.results, outcome.normalized_input["title"], offer).values())))
    for page in root.iter("diagram"):
        cells = [c for c in page.iter("mxCell")]
        ids = [c.get("id") for c in cells]
        assert len(ids) == len(set(ids)) and len(ids) > 5
    if offer == "onprem":
        assert re.search("CHÚ THÍCH", ET.tostring(root, encoding="unicode"))
