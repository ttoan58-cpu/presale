"use client";

import { useState } from "react";

import { api, type Calculation, message, num } from "@/lib/api";

const STATUS = { pass: "Đạt", fail: "Không đạt", warn: "Cần xem lại", not_evaluated: "Chưa đánh giá" };

function Load({ label, value, target }: { label: string; value: number; target: number }) {
  const state = value > 100 ? "fail" : value > target ? "warn" : "pass";
  return (
    <div className="load">
      <span>{label}</span>
      <span className="track">
        <i className={state} style={{ width: `${Math.min(value, 100)}%` }} />
        <b style={{ left: `${target}%` }} />
      </span>
      <strong>{num(value)}%</strong>
    </div>
  );
}

export function SizingResult({ calculation, stale }: { calculation: Calculation; stale: boolean }) {
  const { outcome, revision, id } = calculation;
  const { results: r, errors, warnings, assumptions, checks, trace } = outcome;
  const [verified, setVerified] = useState("");
  const cpuTarget = outcome.normalized_input.cpu_target_pct as number;
  const ramTarget = outcome.normalized_input.ram_target_pct as number;
  const spare = r ? r.hosts - r.surviving_hosts : 0;
  const why = r && { cpu: "CPU thiếu trước", ram: "RAM thiếu trước", both: "CPU và RAM cần số server bằng nhau" }[r.limiting_resource];

  return (
    <>
      <section className={errors.length ? "card result blocked" : "card result"}>
        {stale && <p className="notice">Bạn đã sửa số liệu. Kết quả dưới đây là của lần tính {revision}, bấm Tính và lưu để cập nhật.</p>}
        {r ? (
          <>
            <p className="big">
              <strong>{r.hosts}</strong> server
            </p>
            <p>
              Mỗi server {num(r.cores_per_host)} core và {num(r.ram_gb_per_host)} GB RAM, chạy {num(r.total_vms)} máy ảo ở cuối kỳ.{" "}
              {spare ? `Hỏng ${spare} server thì ${r.surviving_hosts} server còn lại gánh tải như dưới đây.` : "Phương án này chưa có server dự phòng."} {why}.
            </p>
            {r.hosts !== r.recommended_hosts && <p className="notice">Bạn chọn {r.hosts} server; công thức đề xuất {r.recommended_hosts}.</p>}
            <Load label={spare ? "CPU khi hỏng" : "CPU"} value={r.cpu_load_failed_pct} target={cpuTarget} />
            <Load label={spare ? "RAM khi hỏng" : "RAM"} value={r.ram_load_failed_pct} target={ramTarget} />
            <p className="muted small">
              Vạch đứng là ngưỡng tải tối đa. Lúc bình thường: CPU {num(r.cpu_load_normal_pct)}%, RAM {num(r.ram_load_normal_pct)}%.
            </p>
          </>
        ) : (
          <p className="big">Chưa ra được số server</p>
        )}
        {[...errors, ...warnings].map((f, index) => (
          <p key={index} className={`notice ${f.severity}`}>
            <strong>{f.severity === "error" ? "Lỗi chặn" : "Cảnh báo"}:</strong> {f.message}
          </p>
        ))}
        <div className="actions">
          <a className="button" href={`/api/v1/calculations/${id}/export.xlsx`} download>
            Xuất Excel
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
      </section>

      <details className="card" open>
        <summary>Giả định cần xác nhận ({assumptions.length})</summary>
        {assumptions.length === 0 && <p className="muted">Mọi thông số đều do người dùng nhập.</p>}
        <ul className="assumptions">
          {assumptions.map((a) => (
            <li key={a.field}>
              <strong>
                {a.label}: {num(a.value)} {a.unit}
              </strong>
              <span className="muted">
                {a.rationale}{" "}
                {a.source && (
                  <a href={a.source} target="_blank" rel="noreferrer">
                    Nguồn
                  </a>
                )}
              </span>
            </li>
          ))}
        </ul>
      </details>

      <details className="card">
        <summary>Các hạng mục kiểm tra</summary>
        <ul className="lines">
          {checks.map((c) => (
            <li key={c.code}>
              <span className={`tag ${c.status}`}>{STATUS[c.status]}</span>
              <span>
                {c.label}
                <br />
                <small className="muted">{c.detail}</small>
              </span>
            </li>
          ))}
        </ul>
      </details>

      <details className="card">
        <summary>Diễn giải từng bước</summary>
        <div className="scroll">
          <table className="trace">
            <tbody>
              {trace.map((t) => (
                <tr key={t.key}>
                  <td>
                    {t.label}
                    <small className="muted">{t.expression}</small>
                  </td>
                  <td>{t.substitution}</td>
                  <td>
                    <strong>{num(t.value)}</strong> {t.unit}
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
