from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

INPUT = {
    "workloads": [{"name": "=1+1", "vm_count": 100, "vcpu_per_vm": 4, "ram_gb_per_vm": 16, "vcpu_per_core": 4}],
    "growth_pct_per_year": 10,
    "sockets": 2,
    "cores_per_socket": 32,
    "dimms_per_socket": 8,
    "dimm_gb": 64,
}


@pytest.fixture
def scenario(login):
    client = login()
    project = client.post("projects", json={"name": "Đổi mới DC"}).json()
    item = client.post(f"projects/{project['id']}/scenarios", json={"name": "Phương án A"}).json()
    return client, project["id"], item["id"]


def test_login_is_required_and_logout_ends_the_session(login):
    client = login()
    assert client.get("auth/me").json()["email"] == client.email
    cookie = client.cookies.get("presales_session")
    client.post("auth/logout")
    client.cookies.set("presales_session", cookie)
    assert client.get("projects").status_code == 401


def test_repeated_wrong_password_locks_the_account(login):
    client = login()
    for _ in range(10):
        assert client.post("auth/login", json={"email": client.email, "password": "sai"}).status_code == 401
    assert client.post("auth/login", json={"email": client.email, "password": "mat-khau-thu-nghiem"}).status_code == 429


def test_calculate_store_verify_and_export(scenario):
    client, project_id, scenario_id = scenario
    url = f"scenarios/{scenario_id}/calculations/server"
    calc = client.post(url, json=INPUT)
    assert calc.status_code == 201
    calc = calc.json()
    assert calc["revision"] == 1 and calc["outcome"]["results"]["hosts"] == 4
    assert client.post(url, json=INPUT | {"growth_pct_per_year": 0}).json()["revision"] == 2

    assert [c["revision"] for c in client.get(url).json()] == [2, 1]
    assert client.get(f"calculations/{calc['id']}").json() == calc
    assert client.post(f"calculations/{calc['id']}/verify").json()["reproducible"] is True

    export = client.get(f"calculations/{calc['id']}/export.xlsx")
    assert 'filename="Doi-moi-DC-Phuong-an-A-server-r1.xlsx"' in export.headers["content-disposition"]
    book = load_workbook(BytesIO(export.content))
    assert book.sheetnames == ["Tóm tắt", "Nhu cầu máy ảo", "Thông số", "Giả định", "Kiểm tra", "Diễn giải"]
    cell = book["Nhu cầu máy ảo"]["A2"]
    assert (cell.value, cell.data_type) == ("=1+1", "s")
    rows = {row[0]: row[1] for row in book["Tóm tắt"].iter_rows(values_only=True)}
    assert rows["Số server của phương án"] == 4

    summary = client.get(f"projects/{project_id}/scenarios").json()
    assert (summary[0]["revision"], summary[0]["results"]["total_vms"]) == (2, 100)


def test_blocked_design_is_stored_and_exported(scenario):
    client, _, scenario_id = scenario
    calc = client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT | {"hypervisor_cores": 64}).json()
    assert calc["outcome"]["results"] is None and calc["outcome"]["errors"]
    assert client.get(f"calculations/{calc['id']}/export.xlsx").status_code == 200


def test_calculations_cannot_be_changed(scenario):
    from app.db import session_factory

    client, _, scenario_id = scenario
    client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT)
    with session_factory()() as db, pytest.raises(DBAPIError, match="immutable"):
        db.execute(text("UPDATE calculations SET revision = 99"))


def test_simultaneous_calculations_get_their_own_revision(scenario):
    client, _, scenario_id = scenario
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT).status_code, range(8)))
    assert codes == [201] * 8
    assert len({c["revision"] for c in client.get(f"scenarios/{scenario_id}/calculations/server").json()}) == 8


def test_clone_keeps_the_source_untouched(scenario):
    client, _, scenario_id = scenario
    client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT)
    copy = client.post(f"scenarios/{scenario_id}/clone", json={"name": "Phương án B"}).json()
    client.post(f"scenarios/{copy['id']}/calculations/server", json=INPUT | {"host_failures": 2})
    hosts = lambda sid: [c["headline"] for c in client.get(f"scenarios/{sid}/calculations/server").json()]  # noqa: E731
    assert (hosts(scenario_id), hosts(copy["id"])) == (["4 server"], ["5 server", "4 server"])


def test_projects_are_private_to_members(scenario, login):
    owner, project_id, scenario_id = scenario
    other = login()
    calc = owner.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT).json()
    for path in (f"projects/{project_id}", f"scenarios/{scenario_id}", f"calculations/{calc['id']}", f"calculations/{calc['id']}/export.xlsx"):
        assert other.get(path).status_code == 404
    assert other.get("projects").json() == []
    assert owner.post(f"projects/{project_id}/members", json={"email": other.email}).status_code == 201
    assert other.get(f"projects/{project_id}").status_code == 200


@pytest.mark.parametrize("role", ["viewer", "reviewer", "catalog_manager"])
def test_read_only_roles_cannot_write(scenario, login, role):
    owner, project_id, scenario_id = scenario
    reader = login(role)
    owner.post(f"projects/{project_id}/members", json={"email": reader.email})
    assert reader.get(f"projects/{project_id}").status_code == 200
    assert reader.post("projects", json={"name": "X"}).status_code == 403
    assert reader.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT).status_code == 403
    assert reader.post(f"projects/{project_id}/requirements", json={"group": "growth", "title": "x", "status": "missing"}).status_code == 403


def test_only_admins_manage_users(login):
    body = {"email": "Moi@Example.com ", "name": "Mới", "role": "engineer", "password": "mat-khau-thu-nghiem"}
    assert login().post("users", json=body).status_code == 403
    admin = login("admin")
    created = admin.post("users", json=body)
    assert created.status_code == 201 and created.json()["email"] == "moi@example.com"
    assert "password" not in created.text
    assert admin.post("users", json=body).status_code == 409
    new = login(email="moi@example.com")
    assert admin.patch(f"users/{created.json()['id']}", json={"active": False}).status_code == 200
    assert new.get("auth/me").status_code == 401
    me = admin.get("auth/me").json()["id"]
    assert admin.patch(f"users/{me}", json={"role": "viewer"}).status_code == 409


def test_requirements_sites_and_audit(scenario):
    client, project_id, _ = scenario
    body = {"group": "availability", "title": "RPO", "value": "", "unit": "phút", "status": "missing", "rationale": ""}
    item = client.post(f"projects/{project_id}/requirements", json=body).json()
    changed = client.put(f"projects/{project_id}/requirements/{item['id']}", json=body | {"value": "15", "status": "confirmed"})
    assert changed.json()["status"] == "confirmed"
    site = client.post(f"projects/{project_id}/sites", json={"name": "DC Hà Nội", "kind": "dc"}).json()
    assert client.delete(f"projects/{project_id}/sites/{site['id']}").status_code == 204
    assert client.get(f"projects/{project_id}/sites").json() == []
    actions = [a["action"] for a in client.get(f"projects/{project_id}/audit").json()]
    assert actions[:4] == ["site.delete", "site.create", "requirement.update", "requirement.create"]


def test_archived_project_is_read_only(scenario):
    client, project_id, scenario_id = scenario
    client.post(f"projects/{project_id}/archive")
    assert client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT).status_code == 409
    assert client.get(f"projects/{project_id}").status_code == 200
    client.post(f"projects/{project_id}/archive?archived=false")
    assert client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT).status_code == 201


def test_invalid_input_names_the_field(scenario):
    client, _, scenario_id = scenario
    bad = client.post(f"scenarios/{scenario_id}/calculations/server", json=INPUT | {"sockets": 0})
    assert bad.status_code == 422 and bad.json()["detail"][0]["loc"] == ["body", "sockets"]


def test_command_line_accounts(login, monkeypatch, capsys):
    import io

    from app import cli

    def run(*args, password="mat-khau-thu-nghiem\n"):
        monkeypatch.setattr("sys.argv", ["cli", *args])
        monkeypatch.setattr("sys.stdin", io.StringIO(password))
        cli.main()

    run("create-admin", "cli@example.com", "CLI")
    with pytest.raises(SystemExit) as found:
        run("has-admin")
    assert found.value.code == 0
    with pytest.raises(SystemExit, match="đã có"):
        run("create-admin", "cli@example.com", "CLI")
    client = login(email="cli@example.com")
    run("set-password", "cli@example.com", password="mot-mat-khau-khac\n")
    assert client.get("auth/me").status_code == 401
    assert client.post("auth/login", json={"email": "cli@example.com", "password": "mot-mat-khau-khac"}).status_code == 200


def test_dossier_import_calculate_and_export(scenario, login):
    client, project_id, scenario_id = scenario
    options = client.get("sizing/dossier/options").json()
    url = f"scenarios/{scenario_id}/calculations/dossier"
    calc = client.post(url, json=options["example"])
    assert calc.status_code == 201, calc.text
    calc = calc.json()
    assert client.post(f"calculations/{calc['id']}/verify").json()["reproducible"] is True
    assert client.get(url).json()[0]["headline"] == f"{sum(i['totals']['machines'] for i in calc['outcome']['results']['items'])} máy, cấp độ 3"
    listed = client.get(f"projects/{project_id}/scenarios").json()[0]
    assert listed["domain"] == "dossier" and listed["results"]["cloud"] == calc["outcome"]["results"]["cloud"]["total"]

    base = f"calculations/{calc['id']}"
    files = {offer: client.get(f"{base}/export.xlsx?offer={offer}") for offer in ("cloud", "onprem")}
    assert 'filename="Doi-moi-DC-Phuong-an-A-onprem-r1.xlsx"' in files["onprem"].headers["content-disposition"]
    assert "Danh mục" in load_workbook(BytesIO(files["onprem"].content)).sheetnames
    assert client.get(f"{base}/diagram.drawio?offer=onprem").text.startswith("<")
    assert client.get(f"{base}/diagram.png?offer=onprem&view=hardware_dc").content.startswith(b"\x89PNG")
    assert client.get(f"{base}/diagram.png?view=none").status_code == 404
    assert client.get(f"{base}/export.xlsx?offer=other").status_code == 422

    read = client.post("sizing/dossier/import", content=files["cloud"].content)
    assert read.status_code == 200 and [i["code"] for i in read.json()["items"]] == ["HT1", "HT2", "HT3"]
    assert client.post("sizing/dossier/import", content=b"x").status_code == 400
    assert client.post("sizing/dossier/import", content=bytes(9 * 1024 * 1024)).status_code == 413

    stranger = login()
    assert {stranger.get(f"{base}/{path}").status_code for path in ("export.xlsx", "diagram.drawio", "diagram.png")} == {404}
    assert login("viewer").post(url, json=options["example"]).status_code == 403
