"use client";

import Link from "next/link";
import { use, useEffect, useRef, useState } from "react";

import { useLoad, useUser } from "@/components/shell";
import { api, ApiError, type Calculation, type CalculationRef, date, type Defaults, message, type Project, type Scenario } from "@/lib/api";
import { SizingResult } from "@/components/sizing-result";

type Group = Record<"name" | "vm_count" | "vcpu_per_vm" | "ram_gb_per_vm" | "vcpu_per_core", string>;
type Form = { workloads: Group[]; fields: Record<string, string> };
type Field = { name: string; label: string; unit: string; required?: boolean };

const EMPTY_GROUP: Group = { name: "", vm_count: "", vcpu_per_vm: "", ram_gb_per_vm: "", vcpu_per_core: "" };
const EMPTY: Form = { workloads: [EMPTY_GROUP], fields: {} };
const EXAMPLE: Form = {
  workloads: [
    { name: "Ứng dụng", vm_count: "60", vcpu_per_vm: "4", ram_gb_per_vm: "16", vcpu_per_core: "3" },
    { name: "Database", vm_count: "8", vcpu_per_vm: "16", ram_gb_per_vm: "128", vcpu_per_core: "1" },
  ],
  fields: { growth_pct_per_year: "10", sockets: "2", cores_per_socket: "32", dimms_per_socket: "8", dimm_gb: "64", memory_channels_per_socket: "8", dimm_slots_per_socket: "16", nic_ports: "4", nic_speed_gbps: "25", peak_network_gbps: "80" },
};

const COLUMNS: [keyof Group, string, string][] = [
  ["name", "Nhóm máy ảo", ""],
  ["vm_count", "Số máy", ""],
  ["vcpu_per_vm", "vCPU mỗi máy", ""],
  ["ram_gb_per_vm", "RAM mỗi máy", "GB"],
  ["vcpu_per_core", "vCPU trên core", ""],
];

const SECTIONS: { title: string; note?: string; open: boolean; fields: Field[] }[] = [
  {
    title: "Tăng trưởng và dự phòng",
    open: true,
    fields: [
      { name: "growth_pct_per_year", label: "Tăng trưởng mỗi năm", unit: "%", required: true },
      { name: "horizon_years", label: "Tính cho", unit: "năm" },
      { name: "host_failures", label: "Số server được phép hỏng", unit: "server" },
      { name: "chosen_hosts", label: "Tự chọn số server", unit: "server" },
    ],
  },
  {
    title: "Cấu hình một server",
    open: true,
    fields: [
      { name: "sockets", label: "Số socket", unit: "socket", required: true },
      { name: "cores_per_socket", label: "Core mỗi socket", unit: "core", required: true },
      { name: "dimms_per_socket", label: "DIMM mỗi socket", unit: "thanh", required: true },
      { name: "dimm_gb", label: "Dung lượng mỗi DIMM", unit: "GB", required: true },
      { name: "memory_channels_per_socket", label: "Kênh RAM mỗi socket", unit: "kênh" },
      { name: "dimm_slots_per_socket", label: "Khe RAM mỗi socket", unit: "khe" },
    ],
  },
  {
    title: "Mạng của server",
    open: false,
    fields: [
      { name: "nic_ports", label: "Cổng mạng mỗi server", unit: "cổng" },
      { name: "nic_speed_gbps", label: "Tốc độ mỗi cổng", unit: "Gbps" },
      { name: "peak_network_gbps", label: "Lưu lượng cao điểm cả cụm", unit: "Gbps" },
    ],
  },
  {
    title: "Ngưỡng và phần dành cho hypervisor",
    note: "Để trống thì dùng giá trị giả định ghi trong ô.",
    open: false,
    fields: [
      { name: "cpu_target_pct", label: "Tải CPU tối đa", unit: "%" },
      { name: "ram_target_pct", label: "Tải RAM tối đa", unit: "%" },
      { name: "hypervisor_cores", label: "Core cho hypervisor", unit: "core" },
      { name: "hypervisor_ram_gb", label: "RAM cho hypervisor", unit: "GB" },
      { name: "vm_ram_overhead_pct", label: "RAM phụ trội mỗi máy ảo", unit: "%" },
      { name: "max_vcpu_per_core", label: "Ngưỡng vCPU trên core", unit: "" },
      { name: "min_hosts", label: "Quy mô cụm tối thiểu", unit: "server" },
    ],
  },
];

const text = (value: unknown) => (value === null || value === undefined ? "" : String(value));

function fromInput(raw: Record<string, unknown>): Form {
  const { workloads, ...fields } = raw as { workloads: Record<string, unknown>[] };
  return {
    workloads: workloads.map((g) => Object.fromEntries(COLUMNS.map(([key]) => [key, text(g[key])])) as Group),
    fields: Object.fromEntries(Object.entries(fields).map(([key, value]) => [key, text(value)])),
  };
}

function toInput(form: Form) {
  const filled = (values: Record<string, string>) => Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim() !== "").map(([k, v]) => [k, k === "name" ? v.trim() : Number(v)]));
  return { ...filled(form.fields), workloads: form.workloads.map(filled) };
}

export default function ScenarioPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: scenario, error } = useLoad<Scenario>(`scenarios/${id}`);
  const { data: defaults } = useLoad<Defaults>("sizing/server/defaults");
  const { data: history, reload } = useLoad<CalculationRef[]>(`scenarios/${id}/calculations/server`);
  if (error) return <p className="notice error">{error}</p>;
  if (!scenario || !defaults || !history) return <p className="muted">Đang tải…</p>;
  return <Workspace scenario={scenario} defaults={defaults} history={history} reload={reload} />;
}

function Workspace({ scenario, defaults, history, reload }: { scenario: Scenario; defaults: Defaults; history: CalculationRef[]; reload: () => Promise<void> }) {
  const { canEdit } = useUser();
  const { data: project } = useLoad<Project>(`projects/${scenario.project_id}`);
  const editable = canEdit && !!project && !project.archived_at;
  const [form, setForm] = useState<Form>(EMPTY);
  const [calculation, setCalculation] = useState<Calculation>();
  const [changed, setChanged] = useState(false);
  const [busy, setBusy] = useState(false);
  const resultRef = useRef<HTMLDivElement>(null);
  const [failure, setFailure] = useState<Error>();
  const problems = failure instanceof ApiError ? failure.fields : {};

  const open = (calculationId: string) =>
    api<Calculation>(`calculations/${calculationId}`).then((calc) => {
      setCalculation(calc);
      setForm(fromInput(calc.raw_input));
      setChanged(false);
      setFailure(undefined);
    }, setFailure);

  const latest = history[0]?.id;
  useEffect(() => {
    if (latest) void open(latest);
    // Only the first load: later calculations are shown by the submit handler.
  }, []);

  const edit = (next: Form) => {
    setForm(next);
    setChanged(true);
  };
  const editGroup = (index: number, key: keyof Group, value: string) => edit({ ...form, workloads: form.workloads.map((g, i) => (i === index ? { ...g, [key]: value } : g)) });

  async function calculate(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFailure(undefined);
    try {
      setCalculation(await api<Calculation>(`scenarios/${scenario.id}/calculations/server`, "POST", toInput(form)));
      setChanged(false);
      // On a phone the result sits below the form.
      if (matchMedia("(max-width: 860px)").matches) resultRef.current?.scrollIntoView();
      await reload();
    } catch (e) {
      setFailure(e as Error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p className="crumb">
        <Link href="/">Dự án</Link> / <Link href={`/projects/${scenario.project_id}`}>{project?.name ?? "…"}</Link> / <Link href={`/scenarios/${scenario.id}`}>{scenario.name}</Link>
      </p>
      <div className="head">
        <h1>Tính nhanh một cụm server</h1>
        {editable && !history.length && (
          <button className="plain" onClick={() => edit(EXAMPLE)}>
            Điền số liệu ví dụ
          </button>
        )}
      </div>
      {scenario.description && <p className="muted">{scenario.description}</p>}
      <div className="workspace">
        <form onSubmit={calculate} noValidate>
          <fieldset disabled={!editable}>
            <section className="card">
              <h2>Nhu cầu máy ảo hiện tại</h2>
              <p className="muted small">Tách nhóm theo loại tải, vì database và web chịu được tỷ lệ vCPU trên core khác nhau. Chưa có số đo thì để trống ô tỷ lệ, công cụ dùng mức an toàn 1:1.</p>
              {form.workloads.map((group, index) => (
                <div className="group" key={index}>
                  {COLUMNS.map(([key, label, unit]) => (
                    <NumberField
                      key={key}
                      label={label}
                      unit={unit}
                      textual={key === "name"}
                      value={group[key]}
                      problem={problems[`workloads.${index}.${key}`]}
                      assumed={key === "vcpu_per_core" ? defaults.vcpu_per_core.value : undefined}
                      onChange={(value) => editGroup(index, key, value)}
                    />
                  ))}
                  {form.workloads.length > 1 && (
                    <button type="button" className="plain" aria-label={`Xoá nhóm ${group.name || index + 1}`} onClick={() => edit({ ...form, workloads: form.workloads.filter((_, i) => i !== index) })}>
                      Xoá nhóm
                    </button>
                  )}
                </div>
              ))}
              {editable && (
                <button type="button" className="plain" onClick={() => edit({ ...form, workloads: [...form.workloads, EMPTY_GROUP] })}>
                  Thêm nhóm máy ảo
                </button>
              )}
            </section>
            {SECTIONS.map((section) => (
              <details className="card" key={section.title} open={section.open || section.fields.some((f) => problems[f.name]) || undefined}>
                <summary>{section.title}</summary>
                {section.note && <p className="muted small">{section.note}</p>}
                <div className="grid">
                  {section.fields.map((field) => (
                    <NumberField
                      key={field.name}
                      label={field.label}
                      unit={field.unit}
                      value={form.fields[field.name] ?? ""}
                      problem={problems[field.name]}
                      assumed={defaults[field.name]?.value}
                      optional={!field.required}
                      onChange={(value) => edit({ ...form, fields: { ...form.fields, [field.name]: value } })}
                    />
                  ))}
                </div>
              </details>
            ))}
          </fieldset>
          {(editable || failure) && (
            <div className="submit">
              {failure && (
                <p className="notice error" role="alert">
                  {message(failure)}
                </p>
              )}
              {editable && (
                <>
                  <button disabled={busy}>{busy ? "Đang tính…" : "Tính và lưu"}</button>
                  <span className="muted small">Mỗi lần tính được lưu riêng, không ghi đè lần trước.</span>
                </>
              )}
            </div>
          )}
        </form>
        <div aria-live="polite" ref={resultRef}>
          {calculation ? (
            <SizingResult key={calculation.id} calculation={calculation} stale={changed} />
          ) : (
            <p className="empty">Nhập nhu cầu máy ảo và cấu hình server, rồi bấm Tính và lưu để xem cần bao nhiêu server.</p>
          )}
          {history.length > 0 && (
            <section className="card">
              <h2>Các lần tính</h2>
              <ul className="lines">
                {history.map((h) => (
                  <li key={h.id} className={h.id === calculation?.id ? "current" : undefined}>
                    <button className="plain" onClick={() => open(h.id)}>
                      Lần {h.revision}
                    </button>
                    <span>{h.headline ?? "Có lỗi chặn"}</span>
                    <span className="muted">
                      {h.created_by}, {date(h.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </>
  );
}

function NumberField({
  label,
  unit,
  value,
  problem,
  assumed,
  optional,
  textual,
  onChange,
}: {
  label: string;
  unit: string;
  value: string;
  problem?: string;
  assumed?: number;
  optional?: boolean;
  textual?: boolean;
  onChange: (value: string) => void;
}) {
  const isAssumed = assumed !== undefined && value === "";
  return (
    <label className={isAssumed ? "field assumed" : "field"}>
      <span>{label}</span>
      <span className="box">
        <input
          type={textual ? "text" : "number"}
          step="any"
          min={0}
          value={value}
          placeholder={assumed !== undefined ? String(assumed) : undefined}
          aria-invalid={problem ? true : undefined}
          onChange={(e) => onChange(e.target.value)}
          onWheel={(e) => e.currentTarget.blur()}
        />
        {unit && <em>{unit}</em>}
      </span>
      {problem ? <small className="bad">{problem}</small> : isAssumed ? <small>Giả định</small> : optional && assumed === undefined && value === "" ? <small className="muted">Không bắt buộc</small> : null}
    </label>
  );
}
