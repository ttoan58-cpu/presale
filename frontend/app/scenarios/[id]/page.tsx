"use client";

import Link from "next/link";
import { use, useEffect, useRef, useState } from "react";

import { Field, Level, Machines, Network, Onprem } from "@/components/dossier-form";
import { DossierResult } from "@/components/dossier-result";
import { useLoad, useUser } from "@/components/shell";
import { api, ApiError, type Calculation, type CalculationRef, date, message, type Project, type Scenario } from "@/lib/api";
import { type DossierResults, emptyForm, type Form, machines, merge, newItem, type Options, readForm, toInput } from "@/lib/dossier";

type Run = Calculation<DossierResults>;

const STEPS = { machines: "1. Danh sách máy", level: "2. Cấp độ ATTT", network: "3. Đường truyền", onprem: "4. Phòng máy on-prem", result: "5. Kết quả và Excel" };
type Step = keyof typeof STEPS;

/** The step whose fields hold a problem reported by the server. */
function stepOf(path: string, options: Options): Step {
  const [head, field] = path.split(".");
  if (head === "assumptions") return { traffic: "network", security: "level", backup: "level", onprem: "onprem" }[options.defaults[field]?.section ?? "onprem"] as Step;
  if (head === "chosen") return field.endsWith("_gbps") && field !== "waf_gbps" ? "network" : "level";
  if (head === "traffic") return "network";
  if (["level", "criteria", "solutions", "legal_basis"].includes(head)) return "level";
  return "machines";
}

export default function ScenarioPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: scenario, error } = useLoad<Scenario>(`scenarios/${id}`);
  const { data: options, error: failed } = useLoad<Options>("sizing/dossier/options");
  const { data: history, reload } = useLoad<CalculationRef[]>(`scenarios/${id}/calculations/dossier`);
  if (error || failed) return <p className="notice error">{error || failed}</p>;
  if (!scenario || !options || !history) return <p className="muted">Đang tải…</p>;
  return <Workspace scenario={scenario} options={options} history={history} reload={reload} />;
}

function Workspace({ scenario, options, history, reload }: { scenario: Scenario; options: Options; history: CalculationRef[]; reload: () => Promise<void> }) {
  const { canEdit } = useUser();
  const { data: project } = useLoad<Project>(`projects/${scenario.project_id}`);
  const editable = canEdit && !!project && !project.archived_at;
  const [form, setForm] = useState<Form>(() => emptyForm(scenario.name, options.legal_basis));
  const [run, setRun] = useState<Run>();
  const [step, setStep] = useState<Step>(history.length ? "result" : "machines");
  const [changed, setChanged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState<string[]>([]);
  const [failure, setFailure] = useState<Error>();
  const picker = useRef<HTMLInputElement>(null);
  const problems = failure instanceof ApiError ? failure.fields : {};

  const open = (calculationId: string) =>
    api<Run>(`calculations/${calculationId}`).then((next) => {
      setRun(next);
      setForm(readForm(next.raw_input, options.legal_basis));
      setChanged(false);
      setFailure(undefined);
    }, setFailure);

  const latest = history[0]?.id;
  useEffect(() => {
    if (latest) void open(latest);
    // Only the first load: later calculations are shown by the submit handler.
  }, []);
  useEffect(() => {
    if (!changed) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", ask);
    return () => removeEventListener("beforeunload", ask);
  }, [changed]);

  const edit = (next: Form) => {
    setForm(next);
    setChanged(true);
  };

  async function upload(files: FileList) {
    setBusy(true);
    setFailure(undefined);
    let next = form;
    const lines: string[] = [];
    for (const file of files) {
      try {
        const read = await api<{ title: string; items: unknown[]; traffic: unknown[]; skipped: string[] }>("sizing/dossier/import", "POST", file);
        const before = new Set(next.items);
        next = merge(next, read);
        const added = next.items.filter((i) => !before.has(i));
        lines.push(`${file.name}: đọc được ${read.items.length} hạng mục, ${added.reduce((n, i) => n + machines(i), 0)} máy, ${read.traffic.length} nhóm truy cập.`);
        lines.push(...read.skipped.map((s) => `Bỏ qua: ${s}`));
      } catch (e) {
        lines.push(`${file.name}: ${message(e)}`);
      }
    }
    if (next !== form) edit(next);
    setNotes(lines);
    setBusy(false);
  }

  async function calculate() {
    setBusy(true);
    setFailure(undefined);
    try {
      setRun(await api<Run>(`scenarios/${scenario.id}/calculations/dossier`, "POST", toInput(form)));
      setChanged(false);
      setStep("result");
      setNotes([]);
      scrollTo({ top: 0 });
      await reload();
    } catch (e) {
      setFailure(e as Error);
      const first = e instanceof ApiError && Object.keys(e.fields)[0];
      if (first !== false && first !== undefined) setStep(stepOf(first, options));
    } finally {
      setBusy(false);
    }
  }

  const props = { form, edit, options, problems };
  const wrong = new Set(Object.keys(problems).map((path) => stepOf(path, options)));
  return (
    <>
      <p className="crumb">
        <Link href="/">Dự án</Link> / <Link href={`/projects/${scenario.project_id}`}>{project?.name ?? "…"}</Link>
      </p>
      <div className="head">
        <h1>{scenario.name}</h1>
        <Link href={`/scenarios/${scenario.id}/server`} className="small">
          Tính nhanh một cụm server
        </Link>
      </div>
      {scenario.description && <p className="muted">{scenario.description}</p>}

      <div className="tabs" role="tablist">
        {(Object.entries(STEPS) as [Step, string][]).map(([key, label]) => (
          <button key={key} role="tab" aria-selected={step === key} onClick={() => setStep(key)}>
            {label}
            {wrong.has(key) && <span className="bad"> (có lỗi)</span>}
          </button>
        ))}
      </div>

      {step !== "result" && (
        <>
          <fieldset disabled={!editable || busy}>
            {step === "machines" && (
              <>
                <section className="card">
                  <div className="grid">
                    <Field label="Tên hồ sơ, in trên Excel" textual wide value={form.title} problem={problems.title} onChange={(title) => edit({ ...form, title })} />
                    <Field label="Ghi chú dưới tên" textual wide value={form.note} problem={problems.note} onChange={(note) => edit({ ...form, note })} />
                  </div>
                  {editable && (
                    <div className="actions">
                      <button type="button" onClick={() => picker.current?.click()}>
                        Tải file Excel đã có
                      </button>
                      <input ref={picker} type="file" accept=".xlsx" multiple hidden onChange={(e) => e.target.files && void upload(e.target.files).then(() => picker.current && (picker.current.value = ""))} />
                      {!form.items.length && (
                        <button type="button" className="plain" onClick={() => edit({ ...readForm(options.example, options.legal_basis) })}>
                          Điền số liệu ví dụ
                        </button>
                      )}
                      <span className="muted small">File cần có sheet với các cột Tên máy chủ, vCPU, RAM, như mẫu bạn đang dùng.</span>
                    </div>
                  )}
                  {notes.map((line, i) => (
                    <p key={i} className="notice" role="status">
                      {line}
                    </p>
                  ))}
                  {!form.items.length && editable && (
                    <p className="empty">
                      Chưa có máy nào. Tải file Excel lên, hoặc{" "}
                      <button type="button" className="plain" onClick={() => edit({ ...form, items: [newItem("HM1")] })}>
                        nhập từ đầu
                      </button>
                    </p>
                  )}
                </section>
                {form.items.length > 0 && <Machines {...props} />}
              </>
            )}
            {step === "level" && <Level {...props} />}
            {step === "network" && <Network {...props} />}
            {step === "onprem" && <Onprem {...props} />}
          </fieldset>
        </>
      )}

      {step === "result" && (
        <>
          {run?.outcome.results ? <DossierResult key={run.id} calculation={run} stale={changed} /> : <p className="empty">Chưa có kết quả. Nhập danh sách máy rồi bấm Tính và lưu.</p>}
          {history.length > 0 && (
            <section className="card">
              <h2>Các lần tính</h2>
              <ul className="lines">
                {history.map((h) => (
                  <li key={h.id} className={h.id === run?.id ? "current" : undefined}>
                    <button className="plain" onClick={() => (!changed || confirm("Bỏ các thay đổi chưa tính?")) && open(h.id)}>
                      Lần {h.revision}
                    </button>
                    <span>{h.headline}</span>
                    <span className="muted">
                      {h.created_by}, {date(h.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      {editable && form.items.length > 0 && (step !== "result" || changed) && (
        <div className="submit">
          {failure && (
            <p className="notice error" role="alert">
              {problems[""] ?? message(failure)}
            </p>
          )}
          <button onClick={() => void calculate()} disabled={busy}>
            {busy ? "Đang tính…" : "Tính và lưu"}
          </button>
          <span className="muted small">Chỉ cần danh sách máy là tính được. Các bước sau có sẵn giá trị giả định.</span>
        </div>
      )}
    </>
  );
}
