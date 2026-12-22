import type { Totals } from "@/lib/api";

export type Site = "dc" | "dr";
export type Machine = {
  zone: string;
  name: string;
  function: string;
  count: string;
  vcpu: string;
  ram_gb: string;
  gpu: string;
  os_gb: string;
  data_gb: string;
  storage: string;
  note: string;
  proposed: boolean;
  database: boolean;
  k8s: boolean;
  backup: boolean;
};
export type Item = { code: string; name: string; site: Site; groups: Machine[] };
export type Traffic = { name: string; kind: "users" | "requests"; basis: string; quantity: string; size: string; note: string };
/** What the form edits: numbers stay text until they are sent, so an empty cell is not a zero. */
export type Form = {
  title: string;
  note: string;
  level: number;
  criteria: string[];
  solutions: string[] | null;
  legal_basis: string;
  items: Item[];
  traffic: Traffic[];
  offsite_copy: boolean;
  storage_design: "fc" | "ip" | "hci";
  facility: "none" | "rack" | "full";
  security_machines: boolean;
  assumptions: Record<string, string>;
  chosen: Record<string, string>;
};

export type Options = {
  defaults: Record<string, { value: number; unit: string; label: string; rationale: string; section: "traffic" | "security" | "backup" | "onprem" }>;
  criteria: Record<string, { level: number; label: string; article: string }>;
  solutions: Record<string, string>;
  required: Record<string, string[]>;
  zones: Record<string, string>;
  storages: Record<string, string>;
  legal_basis: string;
  example: Record<string, unknown>;
};

type Offer = { plan: string; scale: string; by: string; state?: string };
export type SiteResult = {
  site: Site;
  name: string;
  parts: { section: string; name: string; spec: string; unit: string; qty: number; reason: string }[];
  questions: string[];
} & Record<"hosts" | "gpu_hosts" | "firewalls" | "racks" | "rack_units" | "power_kw", number>;
export type DossierResults = {
  layout: "items" | "sites";
  level: number;
  suggested_level: number | null;
  items: { code: string; name: string; site: Site; totals: Totals }[];
  cloud: {
    peak_gbps: number;
    demand_gbps: number;
    links: { key: string; name: string; plan: string; count: number; gbps: number; note: string }[];
    firewalls: { layer: string; model: string; count: number; need_gbps: number }[];
    firewall_totals: Record<Site, Totals>;
    backup: { extra_gb: number; offsite_gb: number };
    total: Totals;
  };
  onprem: SiteResult[];
  compliance: { name: string; clause: string; state: string; cloud: Offer; onprem: Offer }[];
};

const MACHINE: Machine = { zone: "app", name: "", function: "", count: "1", vcpu: "", ram_gb: "", gpu: "", os_gb: "100", data_gb: "", storage: "block_ssd", note: "", proposed: false, database: false, k8s: false, backup: false };
export const newMachine = (): Machine => ({ ...MACHINE });
export const newItem = (code: string): Item => ({ code, name: "", site: "dc", groups: [newMachine()] });
export const newTraffic = (): Traffic => ({ name: "", kind: "users", basis: "", quantity: "", size: "", note: "" });
export const emptyForm = (title: string, legal_basis: string): Form => ({
  title,
  note: "",
  level: 3,
  criteria: [],
  solutions: null,
  legal_basis,
  items: [],
  traffic: [],
  offsite_copy: true,
  storage_design: "fc",
  facility: "rack",
  security_machines: true,
  assumptions: {},
  chosen: {},
});

const text = (value: unknown) => (value === null || value === undefined ? "" : String(value));
/** Fill the blanks of `shape` with `raw`, keeping text and yes/no fields apart. */
const read = <T extends object>(shape: T, raw: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(shape).map(([key, blank]) => [key, raw[key] === undefined ? blank : typeof blank === "boolean" ? Boolean(raw[key]) : text(raw[key])])) as T;

const blankZero = (value: string) => (value === "0" ? "" : value);
export function readItems(raw: unknown): Item[] {
  return (raw as (Item & { groups: Record<string, unknown>[] })[]).map(({ code, name, site = "dc", groups }) => ({
    code,
    name,
    site,
    groups: groups.map((g) => {
      const m = read(MACHINE, g);
      return { ...m, vcpu: blankZero(m.vcpu), ram_gb: blankZero(m.ram_gb), os_gb: blankZero(m.os_gb), data_gb: blankZero(m.data_gb) };
    }),
  }));
}
export const readTraffic = (raw: unknown) => (raw as Record<string, unknown>[]).map((t) => read(newTraffic(), t));

export function readForm(raw: Record<string, unknown>, legal_basis: string): Form {
  const strings = (value: unknown) => Object.fromEntries(Object.entries((value ?? {}) as object).filter(([, v]) => v !== null).map(([k, v]) => [k, text(v)]));
  return {
    ...emptyForm("", legal_basis),
    ...raw,
    items: readItems(raw.items),
    traffic: readTraffic(raw.traffic ?? []),
    assumptions: strings(raw.assumptions),
    chosen: strings(raw.chosen),
  };
}

export function toInput(form: Form) {
  const number = (value: string) => (value.trim() === "" ? 0 : Number(value));
  const filled = (values: Record<string, string>) => Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim() !== "").map(([k, v]) => [k, k.startsWith("firewall_d") ? v : Number(v)]));
  return {
    ...form,
    items: form.items.map((i) => ({
      ...i,
      groups: i.groups.map((g) => ({ ...g, count: number(g.count), vcpu: number(g.vcpu), ram_gb: number(g.ram_gb), os_gb: number(g.os_gb), data_gb: number(g.data_gb) })),
    })),
    traffic: form.traffic.map((t) => ({ ...t, quantity: number(t.quantity), size: number(t.size) })),
    assumptions: filled(form.assumptions),
    chosen: filled(form.chosen),
  };
}

/** Add what a file holds: a work item with the same code, or a traffic row with the same name, is replaced. */
export function merge(form: Form, file: { title: string; items: unknown; traffic: unknown }): Form {
  const items = readItems(file.items);
  const traffic = readTraffic(file.traffic);
  const codes = new Set(items.map((i) => i.code.toLowerCase()));
  const names = new Set(traffic.map((t) => t.name));
  return {
    ...form,
    title: form.items.length ? form.title : file.title || form.title,
    items: [...form.items.filter((i) => !codes.has(i.code.toLowerCase())), ...items],
    traffic: [...form.traffic.filter((t) => !names.has(t.name)), ...traffic],
  };
}

/** Text compared without case or Vietnamese marks, so "Lưu trữ" pasted as "luu tru" still matches. */
const plain = (value: string) =>
  value
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replace(/đ/gi, "d")
    .trim()
    .toLowerCase();

export const PASTE = ["zone", "name", "count", "vcpu", "ram_gb", "os_gb", "data_gb", "storage", "gpu"] as const;

/** Spread cells copied from Excel over the table, starting at the cell they were pasted into. */
export function paste(groups: Machine[], row: number, field: (typeof PASTE)[number], clipboard: string, options: Options): Machine[] {
  const next = groups.map((g) => ({ ...g }));
  const start = PASTE.indexOf(field);
  const lines = clipboard.replace(/\r?\n$/, "").split(/\r?\n/);
  lines.forEach((line, i) => {
    const target = (next[row + i] ??= newMachine());
    line.split("\t").forEach((cell, j) => {
      const key = PASTE[start + j];
      if (!key) return;
      const value = cell.trim();
      if (key === "zone" || key === "storage") {
        const found = Object.entries(key === "zone" ? options.zones : options.storages).find(([id, label]) => plain(label) === plain(value) || id === plain(value));
        if (found) target[key] = found[0];
      } else target[key] = key === "name" || key === "gpu" ? value : /^\d{1,3}([.,\s]\d{3})+$/.test(value) ? value.replace(/[.,\s]/g, "") : value;
    });
  });
  return next;
}

export const machines = (item: Item) => item.groups.reduce((n, g) => n + (Number(g.vcpu) > 0 ? Number(g.count) || 0 : 0), 0);
