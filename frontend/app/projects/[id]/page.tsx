"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ReactNode, use, useState } from "react";

import { type FormField, QuickForm, useLoad, useUser } from "@/components/shell";
import { api, date, type DossierSummary, message, num, type Project, type Results, type Scenario, type ScenarioSummary } from "@/lib/api";

const TABS = { scenarios: "Phương án", requirements: "Yêu cầu", team: "Site và thành viên", audit: "Nhật ký" };

type Requirement = { id: string; group: string; title: string; value: string; unit: string; status: string; rationale: string };

const GROUPS = { business: "Nghiệp vụ", technical: "Kỹ thuật", availability: "Sẵn sàng", growth: "Tăng trưởng" };
const STATUSES = { missing: "Còn thiếu", assumed: "Giả định", confirmed: "Đã xác nhận", not_applicable: "Không áp dụng" };
const SITES = { dc: "DC", dr: "DR", branch: "Chi nhánh", other: "Khác" };

const ACTIONS: Record<string, string> = {
  "project.create": "Tạo dự án",
  "project.update": "Sửa thông tin dự án",
  "project.archive": "Lưu trữ dự án",
  "project.restore": "Mở lại dự án",
  "member.add": "Thêm thành viên",
  "member.remove": "Gỡ thành viên",
  "site.create": "Thêm site",
  "site.update": "Sửa site",
  "site.delete": "Xoá site",
  "requirement.create": "Thêm yêu cầu",
  "requirement.update": "Sửa yêu cầu",
  "requirement.delete": "Xoá yêu cầu",
  "scenario.create": "Tạo phương án",
  "scenario.update": "Sửa phương án",
  "scenario.archive": "Bỏ phương án",
  "scenario.clone": "Nhân bản phương án",
  "calculation.create": "Tính sizing",
  "calculation.export": "Xuất Excel",
};

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { canEdit } = useUser();
  const { data: project, error, reload } = useLoad<Project>(`projects/${id}`);
  const [tab, setTab] = useState<keyof typeof TABS>("scenarios");
  if (error) return <p className="notice error">{error}</p>;
  if (!project) return <p className="muted">Đang tải…</p>;

  const editable = canEdit && !project.archived_at;
  const facts = [project.customer, project.end_user && `Sử dụng: ${project.end_user}`, project.integrator && `Tích hợp: ${project.integrator}`].filter(Boolean);
  return (
    <>
      <p className="crumb">
        <Link href="/">Dự án</Link>
      </p>
      <div className="head">
        <h1>{project.name}</h1>
        {canEdit && (
          <button className="plain" onClick={() => api(`projects/${id}/archive?archived=${!project.archived_at}`, "POST").then(reload)}>
            {project.archived_at ? "Mở lại dự án" : "Lưu trữ dự án"}
          </button>
        )}
      </div>
      <p className="muted">{facts.join(" · ") || "Chưa ghi khách hàng"}</p>
      {project.archived_at && <p className="notice">Dự án đã lưu trữ nên chỉ xem được.</p>}
      <div className="tabs" role="tablist">
        {Object.entries(TABS).map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key as keyof typeof TABS)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "scenarios" && <Scenarios projectId={id} editable={editable} />}
      {tab === "requirements" && <Requirements projectId={id} editable={editable} />}
      {tab === "team" && <Team projectId={id} editable={editable} />}
      {tab === "audit" && <Audit projectId={id} />}
    </>
  );
}

const LIMIT = { cpu: "CPU", ram: "RAM", both: "CPU và RAM" };
const COMPARE: [string, (r: Results) => ReactNode][] = [
  ["Số server", (r) => <strong>{r.hosts}</strong>],
  ["Cấu hình mỗi server", (r) => `${num(r.cores_per_host)} core, ${num(r.ram_gb_per_host)} GB RAM`],
  ["Máy ảo cuối kỳ", (r) => num(r.total_vms)],
  ["Tải CPU, RAM khi hỏng server", (r) => `${num(r.cpu_load_failed_pct)}%, ${num(r.ram_load_failed_pct)}%`],
  ["Tài nguyên thiếu trước", (r) => LIMIT[r.limiting_resource]],
];
const COMPARE_DOSSIER: [string, (r: DossierSummary) => ReactNode][] = [
  ["Cấp độ ATTT", (r) => r.level],
  ["Máy ảo, gồm tường lửa", (r) => num(r.cloud.machines)],
  ["vCPU", (r) => num(r.cloud.vcpu)],
  ["RAM", (r) => `${num(r.cloud.ram_gb)} GB`],
  ["Lưu trữ trên cloud", (r) => `${num(r.cloud.storage_gb)} GB`],
  ["Server on-prem", (r) => <strong>{num(r.onprem.hosts + r.onprem.gpu_hosts)}</strong>],
  ["Tủ rack, công suất", (r) => `${num(r.onprem.racks)} rack, ${num(r.onprem.power_kw)} kW`],
];

function Scenarios({ projectId, editable }: { projectId: string; editable: boolean }) {
  const { data, error, reload } = useLoad<ScenarioSummary[]>(`projects/${projectId}/scenarios`);
  const router = useRouter();
  const [failed, setFailed] = useState("");
  const run = (task: Promise<unknown>) => task.then(() => setFailed(""), (e) => setFailed(message(e))).then(reload);
  return (
    <>
      {(error || failed) && <p className="notice error">{error || failed}</p>}
      {data?.length === 0 && <p className="empty">Chưa có phương án. Tạo phương án đầu tiên để tải file Excel lên hoặc nhập danh sách máy.</p>}
      {!!data?.length && (
        <div className="scroll">
          <table className="compare">
            <thead>
              <tr>
                <th>So sánh phương án</th>
                {data.map((s) => (
                  <th key={s.id}>
                    <Link href={`/scenarios/${s.id}`}>{s.name}</Link>
                    <small>{s.revision ? `Lần tính ${s.revision}` : "Chưa tính"}</small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.some((s) => s.domain === "dossier") &&
                COMPARE_DOSSIER.map(([label, show]) => (
                  <tr key={label}>
                    <th>{label}</th>
                    {data.map((s) => (
                      <td key={s.id}>{s.domain === "dossier" && s.results ? show(s.results as DossierSummary) : ""}</td>
                    ))}
                  </tr>
                ))}
              {data.some((s) => s.domain === "server") &&
                COMPARE.map(([label, show]) => (
                  <tr key={label}>
                    <th>{label}</th>
                    {data.map((s) => (
                      <td key={s.id}>{s.domain === "server" && s.results ? show(s.results as Results) : ""}</td>
                    ))}
                  </tr>
                ))}
              <tr>
                <th>Lỗi và cảnh báo</th>
                {data.map((s) => (
                  <td key={s.id}>
                    {s.revision && (
                      <>
                        {s.error_count > 0 && <span className="tag fail">{s.error_count} lỗi chặn</span>} {s.warning_count > 0 && <span className="tag warn">{s.warning_count} cảnh báo</span>}
                        {!s.error_count && !s.warning_count && <span className="tag pass">Không có</span>}
                      </>
                    )}
                  </td>
                ))}
              </tr>
              {editable && (
                <tr>
                  <th />
                  {data.map((s) => (
                    <td key={s.id}>
                      <button className="plain" onClick={() => run(api(`scenarios/${s.id}/clone`, "POST", { name: `${s.name} (bản sao)`.slice(0, 200), description: s.description }))}>
                        Nhân bản
                      </button>
                      <button className="plain" onClick={() => confirm(`Bỏ "${s.name}" khỏi dự án?`) && run(api(`scenarios/${s.id}/archive`, "POST"))}>
                        Bỏ
                      </button>
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {editable && (
        <section className="card">
          <h2>Phương án mới</h2>
          <QuickForm
            fields={[
              { name: "name", label: "Tên phương án", required: true },
              { name: "description", label: "Mô tả" },
            ]}
            submit="Tạo và nhập số liệu"
            action={async (values) => router.push(`/scenarios/${(await api<Scenario>(`projects/${projectId}/scenarios`, "POST", values)).id}`)}
          />
        </section>
      )}
    </>
  );
}

const REQUIREMENT_FIELDS: FormField[] = [
  { name: "title", label: "Yêu cầu", required: true },
  { name: "group", label: "Nhóm", options: GROUPS },
  { name: "value", label: "Giá trị" },
  { name: "unit", label: "Đơn vị" },
  { name: "status", label: "Trạng thái", options: STATUSES },
  { name: "rationale", label: "Căn cứ hoặc ghi chú" },
];

function Requirements({ projectId, editable }: { projectId: string; editable: boolean }) {
  const path = `projects/${projectId}/requirements`;
  const { data, error, reload } = useLoad<Requirement[]>(path);
  const [editing, setEditing] = useState<Requirement>();
  const missing = data?.filter((r) => r.status === "missing").length ?? 0;
  const assumed = data?.filter((r) => r.status === "assumed").length ?? 0;
  return (
    <>
      {error && <p className="notice error">{error}</p>}
      {data?.length === 0 && <p className="empty">Chưa có yêu cầu nào.</p>}
      {(missing > 0 || assumed > 0) && (
        <p className="notice">
          Còn {missing} yêu cầu thiếu và {assumed} giả định cần khách xác nhận.
        </p>
      )}
      {!!data?.length && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Yêu cầu</th>
                <th>Nhóm</th>
                <th>Giá trị</th>
                <th>Trạng thái</th>
                <th>Căn cứ</th>
                {editable && <th />}
              </tr>
            </thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.id}>
                  <td>{r.title}</td>
                  <td>{GROUPS[r.group as keyof typeof GROUPS]}</td>
                  <td>
                    {r.value} {r.unit}
                  </td>
                  <td>
                    <span className={`tag ${{ missing: "fail", assumed: "warn", confirmed: "pass" }[r.status] ?? ""}`}>{STATUSES[r.status as keyof typeof STATUSES]}</span>
                  </td>
                  <td>{r.rationale}</td>
                  {editable && (
                    <td>
                      <button className="plain" onClick={() => setEditing(r)}>
                        Sửa
                      </button>
                      <button
                        className="plain"
                        onClick={() =>
                          api(`${path}/${r.id}`, "DELETE").then(() => {
                            setEditing(undefined);
                            return reload();
                          })
                        }
                      >
                        Xoá
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editable && (
        <section className="card">
          <h2>{editing ? "Sửa yêu cầu" : "Thêm yêu cầu"}</h2>
          <QuickForm
            key={editing?.id ?? "new"}
            fields={REQUIREMENT_FIELDS}
            initial={editing}
            submit={editing ? "Lưu thay đổi" : "Thêm yêu cầu"}
            onCancel={editing && (() => setEditing(undefined))}
            action={async (values) => {
              await (editing ? api(`${path}/${editing.id}`, "PUT", values) : api(path, "POST", values));
              setEditing(undefined);
              await reload();
            }}
          />
        </section>
      )}
    </>
  );
}

function Team({ projectId, editable }: { projectId: string; editable: boolean }) {
  const { user } = useUser();
  const sites = useLoad<{ id: string; name: string; kind: keyof typeof SITES }[]>(`projects/${projectId}/sites`);
  const members = useLoad<{ id: string; name: string; email: string }[]>(`projects/${projectId}/members`);
  return (
    <div className="two">
      <section className="card">
        <h2>Site</h2>
        <ul className="lines">
          {sites.data?.map((s) => (
            <li key={s.id}>
              {s.name} <span className="tag">{SITES[s.kind]}</span>
              {editable && (
                <button className="plain" onClick={() => api(`projects/${projectId}/sites/${s.id}`, "DELETE").then(sites.reload)}>
                  Xoá
                </button>
              )}
            </li>
          ))}
        </ul>
        {sites.data?.length === 0 && <p className="muted">Chưa có site nào.</p>}
        {editable && (
          <QuickForm
            fields={[
              { name: "name", label: "Tên site", required: true },
              { name: "kind", label: "Loại", options: SITES },
            ]}
            submit="Thêm site"
            action={(values) => api(`projects/${projectId}/sites`, "POST", values).then(sites.reload)}
          />
        )}
      </section>
      <section className="card">
        <h2>Thành viên</h2>
        <ul className="lines">
          {members.data?.map((m) => (
            <li key={m.id}>
              {m.name} <span className="muted">{m.email}</span>
              {editable && m.id !== user.id && (
                <button className="plain" onClick={() => api(`projects/${projectId}/members/${m.id}`, "DELETE").then(members.reload)}>
                  Gỡ
                </button>
              )}
            </li>
          ))}
        </ul>
        {editable && (
          <QuickForm
            fields={[{ name: "email", label: "Email đã có tài khoản", type: "email", required: true }]}
            submit="Thêm thành viên"
            action={(values) => api(`projects/${projectId}/members`, "POST", values).then(members.reload)}
          />
        )}
      </section>
    </div>
  );
}

function Audit({ projectId }: { projectId: string }) {
  const { data, error } = useLoad<{ at: string; user: string | null; action: string; detail: Record<string, unknown> }[]>(`projects/${projectId}/audit`);
  return (
    <>
      {error && <p className="notice error">{error}</p>}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Thời điểm</th>
              <th>Người làm</th>
              <th>Việc</th>
              <th>Chi tiết</th>
            </tr>
          </thead>
          <tbody>
            {data?.map((row, index) => {
              const value = row.detail.value as { title?: string; name?: string } | undefined;
              const after = row.detail.after as { title?: string; name?: string } | string | undefined;
              const about = row.detail.name ?? row.detail.scenario ?? value?.title ?? value?.name ?? (typeof after === "string" ? after : (after?.title ?? after?.name));
              return (
                <tr key={index}>
                  <td>{date(row.at)}</td>
                  <td>{row.user}</td>
                  <td>{ACTIONS[row.action] ?? row.action}</td>
                  <td>
                    {about as string}
                    {row.detail.revision ? `, lần tính ${row.detail.revision}` : ""}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
