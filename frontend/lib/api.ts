export type Role = "admin" | "engineer" | "reviewer" | "catalog_manager" | "viewer";
export type User = { id: string; email: string; name: string; role: Role; active: boolean };
export type Project = {
  id: string;
  name: string;
  customer: string;
  end_user: string;
  integrator: string;
  notes: string;
  created_at: string;
  archived_at: string | null;
};
export type Scenario = { id: string; project_id: string; name: string; description: string; created_at: string };
export type Results = {
  total_vms: number;
  total_vcpu: number;
  required_cores: number;
  required_ram_gb: number;
  hosts_by_cpu: number;
  hosts_by_ram: number;
  limiting_resource: "cpu" | "ram" | "both";
  minimum_hosts: number;
  recommended_hosts: number;
  hosts: number;
  surviving_hosts: number;
  cores_per_host: number;
  ram_gb_per_host: number;
  total_cores: number;
  total_ram_gb: number;
  cpu_load_normal_pct: number;
  cpu_load_failed_pct: number;
  ram_load_normal_pct: number;
  ram_load_failed_pct: number;
  vcpu_per_core_failed: number;
  network_ports: number | null;
};
export type Totals = Record<"machines" | "vcpu" | "ram_gb" | "gpu" | "ssd_gb" | "hdd_gb" | "s3_gb" | "storage_gb", number>;
export type DossierSummary = { level: number; cloud: Totals; onprem: Record<"hosts" | "gpu_hosts" | "racks" | "power_kw", number> };
export type ScenarioSummary = Scenario & {
  revision: number | null;
  domain: "server" | "dossier" | null;
  results: unknown;
  warning_count: number;
  error_count: number;
};
export type Finding = { code: string; severity: "error" | "warning"; message: string; field: string | null };
export type Outcome<R = Results> = {
  formula_id: string;
  formula_version: string;
  normalized_input: Record<string, unknown>;
  results: R | null;
  warnings: Finding[];
  errors: Finding[];
  assumptions: { field: string; label: string; value: number; unit: string; rationale: string; source: string | null }[];
  checks: { code: string; label: string; status: "pass" | "fail" | "warn" | "not_evaluated"; detail: string }[];
  trace: { key: string; label: string; expression: string; substitution: string; value: number; unit: string }[];
};
export type Calculation<R = Results> = {
  id: string;
  scenario_id: string;
  revision: number;
  created_at: string;
  raw_input: Record<string, unknown>;
  outcome: Outcome<R>;
};
export type CalculationRef = {
  id: string;
  revision: number;
  formula_version: string;
  created_at: string;
  created_by: string;
  headline: string | null;
  warning_count: number;
  error_count: number;
};
export type Defaults = Record<string, { value: number; unit: string; label?: string; rationale?: string; source?: string | null }>;

/** `fields` maps an input path such as "workloads.0.vm_count" to its message. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly fields: Record<string, string> = {},
  ) {
    super(message);
  }
}

type Issue = { loc: (string | number)[]; type: string; msg: string; ctx?: Record<string, number> };

function describe({ type, msg, ctx = {} }: Issue): string {
  switch (type) {
    case "missing":
    case "string_too_short":
      return ctx.min_length > 1 ? `Cần ít nhất ${ctx.min_length} ký tự` : "Cần nhập";
    case "greater_than_equal":
      return `Từ ${ctx.ge} trở lên`;
    case "greater_than":
      return `Phải lớn hơn ${ctx.gt}`;
    case "less_than_equal":
      return `Tối đa ${ctx.le}`;
    case "int_from_float":
    case "int_type":
      return "Phải là số nguyên";
    case "string_pattern_mismatch":
      return "Chưa đúng định dạng";
    case "too_short":
      return "Cần ít nhất một dòng";
    case "value_error":
      return msg.replace(/^Value error, /, "");
    default:
      return msg;
  }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const file = body instanceof Blob;
  let response: Response;
  try {
    response = await fetch(`/api/v1/${path}`, {
      method,
      headers: body === undefined || file ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : file ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Không kết nối được máy chủ. Hãy kiểm tra mạng rồi thử lại.");
  }
  if (response.ok) return (response.status === 204 ? undefined : await response.json()) as T;

  const detail = (await response.json().catch(() => null))?.detail;
  if (response.status === 401 && path !== "auth/login" && location.pathname !== "/login") {
    location.assign("/login");
  }
  if (Array.isArray(detail)) {
    const fields = Object.fromEntries((detail as Issue[]).map((issue) => [issue.loc.slice(1).join("."), describe(issue)]));
    throw new ApiError(response.status, "Một số ô chưa đúng. Hãy sửa các ô được đánh dấu.", fields);
  }
  throw new ApiError(response.status, typeof detail === "string" ? detail : "Máy chủ gặp lỗi. Hãy thử lại sau.");
}

export const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

const formatter = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
export const num = (value: number) => formatter.format(value);
export const date = (value: string) => new Date(value).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" });

export const ROLES: Record<Role, string> = {
  admin: "Quản trị viên",
  engineer: "Kỹ sư presales",
  reviewer: "Người duyệt",
  catalog_manager: "Quản lý danh mục",
  viewer: "Chỉ xem",
};
