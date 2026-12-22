"use client";

import { useState } from "react";

import { api, type Calculation, message, num, type Totals } from "@/lib/api";
import type { DossierResults, SiteResult } from "@/lib/dossier";

const STATUS = { pass: "Đạt", fail: "Không đạt", warn: "Cần xem lại", not_evaluated: "Chưa đánh giá" };
const COLUMNS: [keyof Totals, string][] = [
  ["machines", "Số máy"],
  ["vcpu", "vCPU"],
  ["ram_gb", "RAM (GB)"],
  ["gpu", "GPU"],
  ["ssd_gb", "Block SSD (GB)"],
  ["hdd_gb", "Block HDD (GB)"],
  ["s3_gb", "Object S3 (GB)"],
  ["storage_gb", "Tổng lưu trữ (GB)"],
];

function TotalsTable({ r }: { r: DossierResults }) {
  const row = (label: string, t: Totals, strong = false) => (
    <tr key={label} className={strong ? "sum" : undefined}>
      <th>{label}</th>
      {COLUMNS.map(([key]) => (
        <td key={key} className="figure">
          {num(t[key] ?? t.ssd_gb + t.hdd_gb + t.s3_gb)}
        </td>
      ))}
    </tr>
  );
  const { backup, firewall_totals, total } = r.cloud;
  const store = (s3: number) => ({ machines: 0, vcpu: 0, ram_gb: 0, gpu: 0, ssd_gb: 0, hdd_gb: 0, s3_gb: s3, storage_gb: s3 });
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Hạng mục</th>
            {COLUMNS.map(([key, label]) => (
              <th key={key} className="figure">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {r.items.map((i) => row(`${i.code} · ${i.name}`, i.totals))}
          {row(`Tường lửa${r.layout === "sites" ? " DC1" : ""}`, firewall_totals.dc)}
          {r.layout === "sites" && row("Tường lửa DR", firewall_totals.dr)}
          {backup.extra_gb > 0 && row("Kho sao lưu bổ sung", store(backup.extra_gb))}
          {backup.offsite_gb > 0 && row("Bản sao cách biệt", store(backup.offsite_gb))}
          {row("Tổng", total, true)}
        </tbody>
      </table>
    </div>
  );
}

function Diagram({ src, alt }: { src: string; alt: string }) {
  return (
    <a href={src} target="_blank" rel="noreferrer" className="diagram" title="Mở ảnh lớn">
      <img src={src} alt={alt} loading="lazy" />
    </a>
  );
}

function Parts({ site }: { site: SiteResult }) {
  const sections = [...new Set(site.parts.map((p) => p.section))];
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Hạng mục</th>
            <th>Yêu cầu tối thiểu</th>
            <th className="figure">Số lượng</th>
            <th>Căn cứ</th>
          </tr>
        </thead>
        {sections.map((section) => (
          <tbody key={section}>
            <tr className="sum">
              <th colSpan={4}>{section}</th>
            </tr>
            {site.parts
              .filter((p) => p.section === section)
              .map((p, i) => (
                <tr key={i}>
                  <td>{p.name}</td>
                  <td className="small">{p.spec}</td>
                  <td className="figure">
                    {num(p.qty)} {p.unit}
                  </td>
                  <td className="small muted">{p.reason}</td>
                </tr>
              ))}
          </tbody>
        ))}
      </table>
    </div>
  );
}

export function DossierResult({ calculation, stale }: { calculation: Calculation<DossierResults>; stale: boolean }) {
  const { outcome, revision, id } = calculation;
  const { warnings, assumptions, checks, trace } = outcome;
  const r = outcome.results!;
  const [offer, setOffer] = useState<"cloud" | "onprem">("cloud");
  const [verified, setVerified] = useState("");
  const file = (name: string, query = "") => `/api/v1/calculations/${id}/${name}?offer=${offer}${query}`;
  const t = r.cloud.total;
  const sum = (key: "hosts" | "gpu_hosts" | "firewalls" | "racks" | "power_kw") => r.onprem.reduce((n, s) => n + s[key], 0);
  const gaps = r.compliance.filter((c) => (c[offer].state ?? c.state) === "Chưa có, cần bổ sung").length;
  return (
    <>
      {stale && <p className="notice">Bạn đã sửa số liệu. Kết quả dưới đây là của lần tính {revision}, bấm Tính và lưu để cập nhật.</p>}
      <div className="offers" role="tablist" aria-label="Phương án triển khai">
        <button role="tab" aria-selected={offer === "cloud"} onClick={() => setOffer("cloud")}>
          <strong>Thuê cloud</strong>
          <span>
            {num(t.machines)} máy, {num(t.vcpu)} vCPU, {num(t.ram_gb)} GB RAM, {num(t.storage_gb / 1000)} TB
          </span>
        </button>
        <button role="tab" aria-selected={offer === "onprem"} onClick={() => setOffer("onprem")}>
          <strong>Mua thiết bị on-prem</strong>
          <span>
            {num(sum("hosts") + sum("gpu_hosts"))} server chạy máy ảo, {num(sum("firewalls"))} tường lửa, {num(sum("racks"))} rack, {num(sum("power_kw"))} kW
          </span>
        </button>
      </div>
      <section className="card">
        <div className="actions">
          <a className="button" href={file("export.xlsx")} download>
            Tải Excel {offer === "cloud" ? "cloud" : "on-prem"}
          </a>
          <a href={file("diagram.drawio")} download>
            Tải sơ đồ draw.io
          </a>
          <button
            className="plain"
            onClick={() =>
              api<{ reproducible: boolean; formula_version: string }>(`calculations/${id}/verify`, "POST").then(
                (v) => setVerified(v.reproducible ? `Tính lại bằng công thức ${v.formula_version} ra kết quả giống hệt.` : "Tính lại ra kết quả khác. Hãy báo quản trị viên."),
                (e) => setVerified(message(e)),
              )
            }
          >
            Kiểm tra tính lại
          </button>
          <span className="muted small" role="status">
            {verified || `Lần tính ${revision}, công thức ${outcome.formula_version}`}
          </span>
        </div>
        <ul className="lines">
          {checks.map((c) => (
            <li key={c.code}>
              <span className={`tag ${c.status}`}>{STATUS[c.status]}</span>
              <span>
                {c.label}. <span className="muted">{c.detail}</span>
              </span>
            </li>
          ))}
        </ul>
        {warnings.map((f, index) => (
          <p key={index} className="notice warning">
            {f.message}
          </p>
        ))}
      </section>

      {offer === "cloud" ? (
        <section className="card">
          <h2>Tổng hợp tài nguyên</h2>
          <TotalsTable r={r} />
          <h2>Đường truyền và tường lửa</h2>
          <ul className="lines">
            {r.cloud.links.map((l) => (
              <li key={l.key}>
                <span>{l.name}</span>
                <strong>
                  {l.count} × {num(l.gbps)} Gbps
                </strong>
                <span className="muted small">{l.note}</span>
              </li>
            ))}
            {r.cloud.firewalls.map((f) => (
              <li key={f.layer}>
                <span>{f.layer}</span>
                <strong>
                  {f.count} × FortiGate-{f.model} hoặc tương đương
                </strong>
                <span className="muted small">Tải kiểm tra {num(f.need_gbps)} Gbps</span>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        r.onprem.map((site) => (
          <section className="card" key={site.site}>
            <h2>
              {site.name}: {site.hosts} server ảo hoá{site.gpu_hosts > 0 && `, ${site.gpu_hosts} server GPU`}, {site.racks} rack, {num(site.power_kw)} kW
            </h2>
            <Diagram src={file("diagram.png", `&view=hardware_${site.site}`)} alt={`Mô hình thiết bị và đấu nối tại ${site.name}`} />
            <details>
              <summary>Danh mục thiết bị, phụ kiện, license ({site.parts.length} dòng)</summary>
              <Parts site={site} />
            </details>
            <details>
              <summary>Câu hỏi cho khách hàng ({site.questions.length})</summary>
              <ol>
                {site.questions.map((q) => (
                  <li key={q}>{q}</li>
                ))}
              </ol>
            </details>
          </section>
        ))
      )}

      <section className="card">
        <h2>Mô hình phân vùng</h2>
        <Diagram src={file("diagram.png")} alt={`Mô hình phân vùng ${offer === "cloud" ? "trên cloud" : "on-prem"}`} />
      </section>

      <details className="card" open={gaps > 0 || undefined}>
        <summary>
          Bảng đáp ứng cấp độ {r.level} ({r.compliance.length} yêu cầu{gaps > 0 && `, còn thiếu ${gaps}`})
        </summary>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Yêu cầu</th>
                <th>TCVN 14423:2026</th>
                <th>Phương án</th>
                <th>Quy mô</th>
                <th>Trạng thái</th>
              </tr>
            </thead>
            <tbody>
              {r.compliance.map((c) => {
                const state = c[offer].state ?? c.state;
                return (
                  <tr key={c.name}>
                    <td>{c.name}</td>
                    <td className="small">{c.clause}</td>
                    <td className="small">{c[offer].plan}</td>
                    <td className="small">{c[offer].scale}</td>
                    <td>
                      <span className={`tag ${{ "Đã có trong hồ sơ": "pass", "Bổ sung": "warn", "Chưa có, cần bổ sung": "fail" }[state] ?? ""}`}>{state}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </details>

      <details className="card">
        <summary>Giả định cần xác nhận ({assumptions.length})</summary>
        <ul className="assumptions columns">
          {assumptions.map((a) => (
            <li key={a.field}>
              <strong>
                {a.label}: {num(a.value)} {a.unit}
              </strong>
              <span className="muted small">{a.rationale}</span>
            </li>
          ))}
        </ul>
      </details>

      <details className="card">
        <summary>Diễn giải từng bước</summary>
        <div className="scroll">
          <table className="trace">
            <tbody>
              {trace.map((s) => (
                <tr key={s.key}>
                  <td>
                    {s.label}
                    <small>{s.expression}</small>
                    <small>{s.substitution}</small>
                  </td>
                  <td>
                    {num(s.value)} {s.unit}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}
