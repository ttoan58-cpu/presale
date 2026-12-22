"use client";

import { type ReactNode, useState } from "react";

import { num } from "@/lib/api";
import { type Form, type Item, type Machine, machines, newItem, newMachine, newTraffic, type Options, PASTE, paste, type Traffic } from "@/lib/dossier";

type Props = { form: Form; edit: (next: Form) => void; options: Options; problems: Record<string, string> };

export function Field({ label, unit, value, problem, assumed, hint, textual, wide, onChange }: { label: string; unit?: string; value: string; problem?: string; assumed?: number; hint?: string; textual?: boolean; wide?: boolean; onChange: (value: string) => void }) {
  const isAssumed = assumed !== undefined && value === "";
  return (
    <label className={`field${isAssumed ? " assumed" : ""}${wide ? " wide" : ""}`} title={hint}>
      <span>{label}</span>
      <span className="box">
        <input
          type={textual ? "text" : "number"}
          step="any"
          min={0}
          value={value}
          placeholder={assumed !== undefined ? num(assumed) : undefined}
          aria-invalid={problem ? true : undefined}
          onChange={(e) => onChange(e.target.value)}
          onWheel={(e) => e.currentTarget.blur()}
        />
        {unit && <em>{unit}</em>}
      </span>
      {problem ? <small className="bad">{problem}</small> : isAssumed ? <small>Giả định</small> : null}
    </label>
  );
}

function Assumed({ section, title, form, edit, options, problems, children }: Props & { section: string; title: string; children?: ReactNode }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      <p className="muted small">Để trống thì tool dùng giá trị in mờ và ghi vào danh sách giả định. Rê chuột vào ô để xem lý do.</p>
      {children}
      <div className="grid">
        {Object.entries(options.defaults)
          .filter(([, d]) => d.section === section)
          .map(([key, d]) => (
            <Field key={key} label={d.label} unit={d.unit} value={form.assumptions[key] ?? ""} assumed={d.value} hint={d.rationale} problem={problems[`assumptions.${key}`]} onChange={(value) => edit({ ...form, assumptions: { ...form.assumptions, [key]: value } })} />
          ))}
      </div>
    </section>
  );
}

function Chosen({ fields, form, edit, problems }: Omit<Props, "options"> & { fields: [string, string, string][] }) {
  return (
    <details className="card" open={fields.some(([key]) => form.chosen[key] || problems[`chosen.${key}`]) || undefined}>
      <summary>Tự chọn thay cho số tool đề xuất</summary>
      <p className="muted small">Dùng khi khách hoặc nhà cung cấp đã chốt. Tool sẽ cảnh báo nếu số bạn chọn thấp hơn nhu cầu.</p>
      <div className="grid">
        {fields.map(([key, label, unit]) => (
          <Field key={key} label={label} unit={unit} value={form.chosen[key] ?? ""} problem={problems[`chosen.${key}`]} onChange={(value) => edit({ ...form, chosen: { ...form.chosen, [key]: value } })} />
        ))}
      </div>
    </details>
  );
}

// ---- 1. Machines ---------------------------------------------------------------------------

const ROLES: Record<string, string> = { "": "Thường", database: "CSDL", k8s: "Node K8s", backup: "Kho sao lưu" };
const NUMBERS: Partial<Record<keyof Machine, string>> = { count: "Số máy", vcpu: "vCPU", ram_gb: "RAM (GB)", os_gb: "Ổ OS (GB)", data_gb: "Ổ dữ liệu (GB)" };

export function Machines({ form, edit, options, problems }: Props) {
  const setItem = (index: number, item: Item) => edit({ ...form, items: form.items.map((it, i) => (i === index ? item : it)) });
  const taken = new Set(form.items.map((i) => i.code.toLowerCase()));
  const free = (base: string) => {
    let code = base;
    for (let n = 2; taken.has(code.toLowerCase()); n++) code = `${base}-${n}`;
    return code;
  };
  const primary = form.items.filter((i) => i.site === "dc");
  return (
    <>
      {form.items.map((item, index) => (
        <ItemTable
          key={index}
          item={item}
          path={`items.${index}`}
          options={options}
          problems={problems}
          onChange={(next) => setItem(index, next)}
          onRemove={() => edit({ ...form, items: form.items.filter((_, i) => i !== index) })}
        />
      ))}
      <div className="actions">
        <button type="button" onClick={() => edit({ ...form, items: [...form.items, newItem(free(`HM${form.items.length + 1}`))] })}>
          Thêm hạng mục
        </button>
        {primary.length > 0 && !form.items.some((i) => i.site === "dr") && (
          <button
            type="button"
            className="plain"
            onClick={() => edit({ ...form, items: [...form.items, ...primary.map((i) => ({ ...i, code: free(`${i.code.slice(0, 20)}-DR`), site: "dr" as const, groups: i.groups.map((g) => ({ ...g })) }))] })}
          >
            Nhân bản toàn bộ sang DR
          </button>
        )}
      </div>
    </>
  );
}

function ItemTable({ item, path, options, problems, onChange, onRemove }: { item: Item; path: string; options: Options; problems: Record<string, string>; onChange: (item: Item) => void; onRemove: () => void }) {
  const [more, setMore] = useState(false);
  const setGroups = (groups: Machine[]) => onChange({ ...item, groups });
  const set = (row: number, change: Partial<Machine>) => setGroups(item.groups.map((g, i) => (i === row ? { ...g, ...change } : g)));

  const cell = (g: Machine, row: number, key: (typeof PASTE)[number] | "function" | "note") => {
    const spread = key !== "function" && key !== "note" ? key : null;
    return (
      <input
        className={key in NUMBERS ? "figure" : undefined}
        inputMode={key in NUMBERS ? "decimal" : undefined}
        aria-label={`${NUMBERS[key as keyof Machine] ?? { name: "Tên máy chủ", gpu: "GPU", function: "Chức năng", note: "Ghi chú" }[key as string]}, dòng ${row + 1}`}
        aria-invalid={problems[`${path}.groups.${row}.${key}`] ? true : undefined}
        value={g[key]}
        onChange={(e) => set(row, { [key]: e.target.value })}
        onPaste={(e) => {
          const clipboard = e.clipboardData.getData("text/plain");
          if (!spread || !/[\t\n]/.test(clipboard.trimEnd())) return;
          e.preventDefault();
          setGroups(paste(item.groups, row, spread, clipboard, options));
        }}
      />
    );
  };

  return (
    <section className="card">
      <div className="item-head">
        <Field label="Mã" textual value={item.code} problem={problems[`${path}.code`]} onChange={(code) => onChange({ ...item, code })} />
        <Field label="Tên hạng mục" textual value={item.name} problem={problems[`${path}.name`]} onChange={(name) => onChange({ ...item, name })} />
        <label className="field">
          <span>Đặt tại</span>
          <select value={item.site} onChange={(e) => onChange({ ...item, site: e.target.value as Item["site"] })}>
            <option value="dc">DC1</option>
            <option value="dr">DR</option>
          </select>
        </label>
        <span className="muted small">
          {num(machines(item))} máy, {num(item.groups.reduce((n, g) => n + (Number(g.vcpu) * Number(g.count) || 0), 0))} vCPU
        </span>
        <button type="button" className="plain" onClick={() => confirm(`Xoá hạng mục ${item.code}?`) && onRemove()}>
          Xoá hạng mục
        </button>
      </div>
      {problems[path] && <p className="bad small">{problems[path]}</p>}
      <div className="scroll">
        <table className="sheet">
          <thead>
            <tr>
              <th>Vùng</th>
              <th className="wide">Tên máy chủ</th>
              {Object.values(NUMBERS).map((label) => (
                <th key={label}>{label}</th>
              ))}
              <th>Loại lưu trữ</th>
              <th className="gpu">GPU</th>
              <th>Vai trò</th>
              {more && (
                <>
                  <th className="wide">Chức năng</th>
                  <th className="wide">Ghi chú</th>
                  <th>Đề xuất</th>
                </>
              )}
              <th />
            </tr>
          </thead>
          <tbody>
            {item.groups.map((g, row) => {
              const wrong = Object.entries(problems).filter(([key]) => key === `${path}.groups.${row}` || key.startsWith(`${path}.groups.${row}.`));
              return [
                <tr key={row}>
                  <td>
                    <select aria-label={`Vùng, dòng ${row + 1}`} value={g.zone} onChange={(e) => set(row, { zone: e.target.value })}>
                      {Object.entries(options.zones).map(([key, label]) => (
                        <option key={key} value={key}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>{cell(g, row, "name")}</td>
                  {(["count", "vcpu", "ram_gb", "os_gb", "data_gb"] as const).map((key) => (
                    <td key={key}>{cell(g, row, key)}</td>
                  ))}
                  <td>
                    <select aria-label={`Loại lưu trữ, dòng ${row + 1}`} value={g.storage} onChange={(e) => set(row, { storage: e.target.value })}>
                      {Object.entries(options.storages).map(([key, label]) => (
                        <option key={key} value={key}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>{cell(g, row, "gpu")}</td>
                  <td>
                    <select
                      aria-label={`Vai trò, dòng ${row + 1}`}
                      value={g.backup ? "backup" : g.database ? "database" : g.k8s ? "k8s" : ""}
                      onChange={(e) => set(row, { database: e.target.value === "database", k8s: e.target.value === "k8s", backup: e.target.value === "backup" })}
                    >
                      {Object.entries(ROLES).map(([key, label]) => (
                        <option key={key} value={key}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </td>
                  {more && (
                    <>
                      <td>{cell(g, row, "function")}</td>
                      <td>{cell(g, row, "note")}</td>
                      <td>
                        <input type="checkbox" aria-label={`Dung lượng đề xuất, dòng ${row + 1}`} checked={g.proposed} onChange={(e) => set(row, { proposed: e.target.checked })} />
                      </td>
                    </>
                  )}
                  <td className="tools">
                    <button type="button" className="plain" aria-label={`Chép dòng ${row + 1}`} onClick={() => setGroups(item.groups.toSpliced(row + 1, 0, { ...g }))}>
                      Chép
                    </button>
                    {item.groups.length > 1 && (
                      <button type="button" className="plain" aria-label={`Xoá dòng ${row + 1}`} onClick={() => setGroups(item.groups.toSpliced(row, 1))}>
                        Xoá
                      </button>
                    )}
                  </td>
                </tr>,
                wrong.length > 0 && (
                  <tr key={`${row}-wrong`} className="wrong">
                    <td colSpan={more ? 14 : 11} className="bad small">
                      {wrong.map(([key, text]) => `${NUMBERS[key.split(".")[4] as keyof Machine] ?? (key.endsWith(".name") ? "Tên máy chủ" : "Dòng này")}: ${text}`).join(". ")}
                    </td>
                  </tr>
                ),
              ];
            })}
          </tbody>
        </table>
      </div>
      <div className="actions">
        <button type="button" className="plain" onClick={() => setGroups([...item.groups, newMachine()])}>
          Thêm dòng
        </button>
        <button type="button" className="plain" onClick={() => setMore(!more)}>
          {more ? "Ẩn bớt cột" : "Hiện cột chức năng, ghi chú"}
        </button>
        <span className="muted small">Có thể chép một vùng ô từ Excel rồi dán vào bảng, theo đúng thứ tự cột.</span>
      </div>
    </section>
  );
}

// ---- 2. Security level ---------------------------------------------------------------------

export function Level(props: Props) {
  const { form, edit, options, problems } = props;
  const suggested = Math.max(0, ...form.criteria.map((c) => options.criteria[c].level));
  const solutions = form.solutions ?? options.required[form.level];
  const toggle = (list: string[], key: string, on: boolean) => (on ? [...list, key] : list.filter((k) => k !== key));
  return (
    <>
      <section className="card">
        <h2>Hệ thống thuộc cấp độ nào</h2>
        <p className="muted small">Chọn các ý đúng với hệ thống. Thuộc nhiều tiêu chí thì lấy cấp cao nhất. Tiêu chí tóm tắt từ Nghị định 331/2026/NĐ-CP, chủ quản hệ thống là bên quyết định.</p>
        <ul className="choices">
          {Object.entries(options.criteria).map(([key, c]) => (
            <li key={key}>
              <label>
                <input type="checkbox" checked={form.criteria.includes(key)} onChange={(e) => edit({ ...form, criteria: toggle(form.criteria, key, e.target.checked) })} />
                <span>
                  {c.label}{" "}
                  <small className="muted">
                    Cấp độ {c.level}, {c.article}
                  </small>
                </span>
              </label>
            </li>
          ))}
        </ul>
        {suggested > 0 && suggested !== form.level && (
          <p className="notice">
            Tiêu chí đã chọn cho cấp độ {suggested}, hồ sơ đang để cấp độ {form.level}.{" "}
            <button type="button" className="plain" onClick={() => edit({ ...form, level: suggested })}>
              Chuyển sang cấp độ {suggested}
            </button>
          </p>
        )}
        <div className="grid">
          <label className="field">
            <span>Cấp độ của hồ sơ</span>
            <select value={form.level} onChange={(e) => edit({ ...form, level: Number(e.target.value) })}>
              {[1, 2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>
                  Cấp độ {n}
                </option>
              ))}
            </select>
          </label>
          <Field label="Căn cứ pháp lý ghi trên Excel" textual wide value={form.legal_basis} problem={problems.legal_basis} onChange={(legal_basis) => edit({ ...form, legal_basis })} />
        </div>
      </section>
      <section className="card">
        <h2>Giải pháp ATTT đưa vào hồ sơ</h2>
        <p className="muted small">
          Tool đã chọn sẵn các giải pháp cấp độ {form.level} yêu cầu. Bỏ một mục bắt buộc thì bảng đáp ứng sẽ ghi còn thiếu.{" "}
          {form.solutions && (
            <button type="button" className="plain" onClick={() => edit({ ...form, solutions: null })}>
              Về mặc định
            </button>
          )}
        </p>
        <ul className="choices columns">
          {Object.entries(options.solutions).map(([key, label]) => (
            <li key={key}>
              <label>
                <input type="checkbox" checked={solutions.includes(key)} onChange={(e) => edit({ ...form, solutions: toggle(solutions, key, e.target.checked) })} />
                <span>
                  {label} {options.required[form.level].includes(key) && <small className="muted">Bắt buộc</small>}
                </span>
              </label>
            </li>
          ))}
          <li>
            <label>
              <input type="checkbox" checked={form.offsite_copy} onChange={(e) => edit({ ...form, offsite_copy: e.target.checked })} />
              <span>
                Bản sao lưu ở nơi khác {form.level >= 2 && <small className="muted">Bắt buộc</small>}
              </span>
            </label>
          </li>
        </ul>
      </section>
      <Assumed {...props} section="security" title="Quy mô để tính dịch vụ ATTT" />
      <Assumed {...props} section="backup" title="Sao lưu" />
      <Chosen
        {...props}
        fields={[
          ["waf_gbps", "WAF", "Gbps"],
          ["waf_rps", "WAF", "yêu cầu/s"],
          ["domains", "Số ứng dụng, tên miền", ""],
          ["eps", "SIEM", "EPS"],
        ]}
      />
    </>
  );
}

// ---- 3. Traffic ----------------------------------------------------------------------------

export function Network(props: Props) {
  const { form, edit, problems } = props;
  const set = (index: number, change: Partial<Traffic>) => edit({ ...form, traffic: form.traffic.map((t, i) => (i === index ? { ...t, ...change } : t)) });
  const mbps = (t: Traffic) => (Number(t.quantity) * Number(t.size) * (t.kind === "users" ? 1 : 0.008)) || 0;
  return (
    <>
      <section className="card">
        <h2>Lưu lượng giờ cao điểm</h2>
        <p className="muted small">Mỗi nhóm truy cập một dòng. Tool dùng tổng này để chọn đường truyền, tường lửa, WAF và mức chống DDoS.</p>
        {form.traffic.length > 0 && (
          <div className="scroll">
            <table className="sheet">
              <thead>
                <tr>
                  <th className="wide">Nhóm truy cập</th>
                  <th>Tính theo</th>
                  <th>Số lượng</th>
                  <th>Mức mỗi đơn vị</th>
                  <th>Mbps</th>
                  <th className="wide">Căn cứ</th>
                  <th className="wide">Ghi chú</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {form.traffic.map((t, i) => {
                  const input = (key: "name" | "quantity" | "size" | "basis" | "note", label: string) => (
                    <input
                      aria-label={`${label}, dòng ${i + 1}`}
                      title={problems[`traffic.${i}.${key}`]}
                      className={key === "quantity" || key === "size" ? "figure" : undefined}
                      aria-invalid={problems[`traffic.${i}.${key}`] ? true : undefined}
                      value={t[key]}
                      onChange={(e) => set(i, { [key]: e.target.value })}
                    />
                  );
                  return (
                    <tr key={i}>
                      <td>{input("name", "Nhóm truy cập")}</td>
                      <td>
                        <select aria-label={`Tính theo, dòng ${i + 1}`} value={t.kind} onChange={(e) => set(i, { kind: e.target.value as Traffic["kind"] })}>
                          <option value="users">Người dùng × Mbps</option>
                          <option value="requests">Yêu cầu/giây × KB</option>
                        </select>
                      </td>
                      <td>{input("quantity", "Số lượng")}</td>
                      <td>{input("size", "Mức mỗi đơn vị")}</td>
                      <td className="figure">{num(mbps(t))}</td>
                      <td>{input("basis", "Căn cứ")}</td>
                      <td>{input("note", "Ghi chú")}</td>
                      <td>
                        <button type="button" className="plain" onClick={() => edit({ ...form, traffic: form.traffic.toSpliced(i, 1) })}>
                          Xoá
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {form.traffic.some((_, i) => ["name", "quantity", "size"].some((k) => problems[`traffic.${i}.${k}`])) && <p className="bad small">Mỗi dòng cần có tên, số lượng và mức mỗi đơn vị lớn hơn 0.</p>}
        <div className="actions">
          <button type="button" className="plain" onClick={() => edit({ ...form, traffic: [...form.traffic, newTraffic()] })}>
            Thêm nhóm truy cập
          </button>
          <span className="muted small">Tổng {num(form.traffic.reduce((n, t) => n + mbps(t), 0) / 1000)} Gbps, chưa gồm dự phòng.</span>
        </div>
      </section>
      <Assumed {...props} section="traffic" title="Đường truyền và nhân bản sang DR" />
      <Chosen
        {...props}
        fields={[
          ["internet_gbps", "Internet DC1, mỗi kênh", "Gbps"],
          ["private_gbps", "Mạng chuyên dùng, mỗi tuyến", "Gbps"],
          ["dr_internet_gbps", "Internet DR, mỗi kênh", "Gbps"],
          ["replication_gbps", "Kênh DC1 – DR", "Gbps"],
        ]}
      />
    </>
  );
}

// ---- 4. On-premises ------------------------------------------------------------------------

export function Onprem(props: Props) {
  const { form, edit } = props;
  return (
    <>
      <section className="card">
        <h2>Lựa chọn khi đặt tại phòng máy của khách</h2>
        <div className="grid">
          <label className="field">
            <span>Kiến trúc lưu trữ</span>
            <select value={form.storage_design} onChange={(e) => edit({ ...form, storage_design: e.target.value as Form["storage_design"] })}>
              <option value="fc">Storage riêng, nối Fibre Channel</option>
              <option value="ip">Storage riêng, nối Ethernet (iSCSI, NVMe/TCP)</option>
              <option value="hci">HCI, ổ đĩa nằm trong server</option>
            </select>
          </label>
          <label className="field">
            <span>Hạ tầng phòng máy trong danh mục</span>
            <select value={form.facility} onChange={(e) => edit({ ...form, facility: e.target.value as Form["facility"] })}>
              <option value="none">Không gồm, khách đã có</option>
              <option value="rack">Chỉ tủ rack, PDU</option>
              <option value="full">Đủ rack, UPS, điều hoà, giám sát</option>
            </select>
          </label>
        </div>
        <ul className="choices">
          <li>
            <label>
              <input type="checkbox" checked={form.security_machines} onChange={(e) => edit({ ...form, security_machines: e.target.checked })} />
              <span>
                Tính thêm máy ảo cho SIEM, PAM, NMS, bản vá, NTP <small className="muted">Trên cloud nhà cung cấp lo phần này</small>
              </span>
            </label>
          </li>
        </ul>
      </section>
      <Assumed {...props} section="onprem" title="Giả định quy đổi sang phần cứng" />
    </>
  );
}
