export class ApiError extends Error {
  constructor(public status: number, message: string, public errors: Record<string, string> = {}, public ref?: string) {
    super(message);
  }
}

function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)orch_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

/** Fired when the server says a login is needed; App shows the login page. */
export const AUTH_REQUIRED = "orch-auth-required";

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken();
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(AUTH_REQUIRED));
  if (res.status === 204) return undefined as T;
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON error page */
  }
  if (!res.ok) {
    const msg = data?.error ?? `HTTP ${res.status}`;
    throw new ApiError(res.status, data?.ref ? `${msg} (ref ${data.ref})` : msg, data?.errors ?? {}, data?.ref);
  }
  return data as T;
}

export type Params = Record<string, string | number | boolean>;

export interface Profile {
  id: number;
  name: string;
  is_active: boolean;
  params: Params;
  created_at: string;
  updated_at: string;
}

export interface FieldMeta {
  rule: string;
  default: string | number | boolean;
}

export type CheckStatus = "pass" | "warn" | "fail" | "skip";

export interface EnvCheckItem {
  id: string;
  label: string;
  status: CheckStatus;
  detail: string;
  error: string;
}

export interface EnvCheck {
  status: CheckStatus;
  mode: "real" | "simulate";
  profile: { id: number; name: string };
  checks: EnvCheckItem[];
}

export type ItemState = "pending" | "checking" | "running" | "ok" | "failed" | "skipped" | "not_started" | "cancelled";
export type RunStatus = "running" | "ok" | "failed" | "cancelled" | "interrupted" | "blocked";

export interface RunItem {
  pdb: string;
  ord: number;
  state: ItemState;
  con_uid: string | null;
  check_status: string | null;
  check_detail: string | null;
  instance: string | null;
  pid: number | null;
  pgid: number | null;
  exit_code: number | null;
  started_at: string | null;
  ended_at: string | null;
  detail: string | null;
  /** Lines of the charbench log with error text (one printed error is several lines). */
  error_count: number | null;
  first_error: string | null;
  /** Failed transactions: the sum of charbench's Errors column (workload runs). */
  failed_txns?: number | null;
  /** How many transactions failed, when, and the PL/SQL statement where the first one did. */
  error_note?: string | null;
  /** Customer ID check: sparse IDs make New Order fail with ORA-01403. Does not fail the check. */
  check_warning?: string | null;
}

export interface Run {
  id: string;
  type: string;
  status: RunStatus;
  phase: string | null;
  params: Record<string, any>;
  run_dir: string;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  summary: Record<string, any> | null;
  message: string | null;
  retry_of: string | null;
  leftovers?: number;
  counts: Partial<Record<ItemState, number>>;
  total: number;
  event_seq: number | null;
  live: boolean;
}

export interface InventoryPdb {
  name: string;
  number: number;
  con_uid: string;
  rw_instances: number;
  n_instances: number;
  restricted: boolean;
  instances: { inst_id: number; instance: string; open_mode: string; restricted: boolean }[];
  soe_loaded: { loaded_at: string; run_id: string; scale: string } | null;
  soe_marker_stale: boolean;
  soe_schemas: { schema_user: string; loaded_at: string; tablespace: string | null; run_id: string | null }[];
  soe_stale_schemas: string[];
  last_check: { status: string; detail: string; instance: string | null; checked_at: string; run_id: string;
                schema_user?: string | null; warning?: string | null } | null;
}

export interface Inventory {
  prefix: string;
  fetched_at: string;
  instances: { inst_id: number; instance: string }[];
  pdbs: InventoryPdb[];
}

/** SOE / <PREFIX>_SOE schema sizes per PDB. A PDB missing from `pdbs` was not open where the query ran. */
export interface SchemaSizes {
  prefix: string;
  fetched_at: string;
  pdbs: Record<string, { total_gb: number; schemas: { schema_user: string; gb: number }[] }>;
}

// What a Swingbench workload needs in each PDB (backend/app/workloads.py).
export interface Requirements {
  label: string; family: string; schema: string; objects: string[]; optional: string[]; data_table: string;
  setup: string; setup_sql: string | null;
}

export interface WorkloadInfo {
  id: string; label: string; config: string; family: "soe" | "stresstest" | "schema"; user: string;
  objects: string[]; optional: string[]; data_table: string; setup: string; notes: string[];
  status: "ready" | "unsupported"; reason: string; setup_sql: string | null;
  path: string; present: boolean; xml_user: string | null; short_names: string[]; xml_error: string | null;
  xml_matches: boolean | null;
}

export interface WorkloadCatalog { workloads: WorkloadInfo[]; bin_dir: string; wizards: string[] }

export interface Plan {
  type: string;
  pdbs: string[];
  count: number;
  missing?: string[];
  not_open?: string[];
  existing?: { name: string; con_uid: string; rw_instances: number }[];
  drop_token?: string | null;
  include_datafiles?: boolean;
  to_create?: number;
  parallel?: number;
  sql_preview?: string;
  blocked?: boolean;
  already_loaded?: string[];
  to_load?: string[];
  command_preview?: string;
  load?: { processes: number; sessions: number; heavy: boolean; message: string };
  runtime_s?: number;
  launch_s?: number;
  warnings: string[];
  example_connect?: string;
  schema_user?: string;
  login_user?: string;
  run_as_user?: string | null;
  run_as_sql?: string | null;
  requirements?: Requirements;
  tablespace?: string;
  schemas?: string[];
  pdb_count?: number;
  unknown?: string[];
  equivalent_command: string;
}

export interface LogFile { index: number; label: string; name: string; exists: boolean; size: number }

export interface SessionState {
  sys_password_set: boolean;
  expires_at: string | null;
  cdb_connect: "local" | "remote";
  connection: string;
}

export interface RunFilter { type?: string; status?: string; q?: string; since?: string; limit?: number; offset?: number }
export interface Artifact { path: string; size: number; mtime: number; kind: "summary" | "results" | "report" | "log" }
export interface Leftover { pdb: string; pid: number; pgid: number; members: number[] }
export interface CompareCell {
  state: string; exit_code: number | null; error_count: number | null; duration_s: number | null; detail: string | null;
  tps: number | null; txns_completed: number | null; txns_failed: number | null;
}
export type ReportFormat = "pdf" | "txt";
export interface SavedReport { pdb: string; format: ReportFormat; file: string; size: number; mtime: number }
export interface Comparison {
  a: Partial<Run>; b: Partial<Run>;
  params: { key: string; label: string; a: unknown; b: unknown; differs: boolean }[];
  warnings?: string[];
  metrics: { key: string; label: string; a: unknown; b: unknown }[];
  pdbs: { pdb: string; a: CompareCell | null; b: CompareCell | null; differs: boolean }[];
  swingbench: {
    pdbs: string[]; tools: Record<ReportFormat, string | null>; reports: SavedReport[];
    max_pdbs: number; report_run: string;
  };
}
export interface ReportResult {
  pdb: string; format: ReportFormat; ok: boolean; file: string | null; error: string | null;
  command: string; log: string; text?: string;
}

export const fileUrl = (runId: string, path: string) =>
  `/api/runs/${runId}/files/${path.split("/").map(encodeURIComponent).join("/")}`;

export interface AuditEntry { id: number; ts: string; actor: string; action: string; run_id: string | null; params: Record<string, unknown> }

export type Role = "admin" | "operator";
export interface AuthState { auth_enabled: boolean; user: string | null; tls: boolean; role: Role | null }
export interface AppUser { username: string; role: Role; created_at: string; updated_at: string; me: boolean }
export interface UserList { users: AppUser[]; admins: number }

/** Per-second charbench figures: `points` rows follow `columns` (t is epoch seconds). */
export type FailurePhase = "logon" | "run" | "end";
export interface FailureDetails {
  pdb: string;
  failed: number;
  transactions: number;
  names: Record<string, string>;
  by_transaction: { name: string; short: string | null; failed: number; transactions: number | null }[];
  result_texts: string[];
  result_read: boolean;
  when: {
    rows: { t: number; errors: number; users: number; users_max: number; tps: number; phase: FailurePhase }[];
    more: number; phases: Partial<Record<FailurePhase, number>>; first_t: number | null; last_t: number | null;
  };
  log: { blocks: { line: number; text: string[] }[]; error_lines: number; suppressed: boolean; truncated: boolean };
  notes: string[];
  live: boolean;
  utc_offset_s: number;
}

export interface Stats {
  available: boolean;
  live: boolean;
  names: string[];
  labels: Record<string, string>;
  columns: string[];
  points: number[][];
  pdbs?: number;
  /** Whole run only: each PDB's TPS in the seconds of `points` ([t, tps of names[0], …]; a missing value is 0). */
  by_pdb?: { names: string[]; points: number[][] };
  utc_offset_s: number;
}

export const api = {
  authState: () => request<AuthState>("GET", "/api/auth/state"),
  login: (username: string, password: string) => request<{ user: string; csrf: string }>("POST", "/api/auth/login", { username, password }),
  logout: () => request<{ user: null }>("POST", "/api/auth/logout"),
  changePassword: (current: string, next: string) =>
    request<{ ok: true; other_sessions_ended: number }>("POST", "/api/auth/password", { current, new: next }),
  users: () => request<UserList>("GET", "/api/users"),
  createUser: (username: string, password: string, role: Role) =>
    request<UserList>("POST", "/api/users", { username, password, role }),
  updateUser: (name: string, change: { password?: string; role?: Role }) =>
    request<UserList>("PUT", `/api/users/${encodeURIComponent(name)}`, change),
  deleteUser: (name: string) => request<UserList>("DELETE", `/api/users/${encodeURIComponent(name)}`),
  session: () => request<SessionState>("GET", "/api/session"),
  setSysPassword: (sys_password: string, hours: number) =>
    request<SessionState>("PUT", "/api/session/sys-password", { sys_password, hours }),
  forgetSysPassword: () => request<SessionState>("DELETE", "/api/session/sys-password"),
  health: () => request<{ status: string; version: string; mode: "real" | "simulate" }>("GET", "/api/health"),
  profiles: () => request<{ profiles: Profile[] }>("GET", "/api/profiles").then((r) => r.profiles),
  fields: () => request<{ fields: Record<string, FieldMeta> }>("GET", "/api/profiles/fields").then((r) => r.fields),
  createProfile: (name: string, params: Params) => request<Profile>("POST", "/api/profiles", { name, params }),
  updateProfile: (id: number, name: string, params: Params) => request<Profile>("PUT", `/api/profiles/${id}`, { name, params }),
  activateProfile: (id: number) => request<Profile>("POST", `/api/profiles/${id}/activate`),
  deleteProfile: (id: number) => request<void>("DELETE", `/api/profiles/${id}`),
  workloads: () => request<WorkloadCatalog>("GET", "/api/workloads"),
  envCheck: (profileId?: number) =>
    request<EnvCheck>("GET", profileId ? `/api/env-check?profile_id=${profileId}` : "/api/env-check"),
  pdbs: (prefix?: string) => request<Inventory>("GET", prefix ? `/api/pdbs?prefix=${encodeURIComponent(prefix)}` : "/api/pdbs"),
  pdbSizes: (prefix?: string) =>
    request<SchemaSizes>("GET", prefix ? `/api/pdbs/sizes?prefix=${encodeURIComponent(prefix)}` : "/api/pdbs/sizes"),
  plan: (type: string, params: Record<string, unknown>) =>
    request<{ plan: Plan; params: Params }>("POST", "/api/runs", { type, params, dry_run: true }),
  startRun: (type: string, params: Record<string, unknown>, secrets: Record<string, string>) =>
    request<{ run_id: string }>("POST", "/api/runs", { type, params, secrets }),
  retryRun: (type: string, runId: string, secrets: Record<string, string>) =>
    request<{ run_id: string }>("POST", "/api/runs", { type, params: {}, secrets, retry_of: runId }),
  importMarkers: (directory: string) =>
    request<{ imported: string[]; stale: string[]; ignored: string[] }>("POST", "/api/pdbs/import-markers", { directory }),
  runs: (limit = 100) => request<{ runs: Run[] }>("GET", `/api/runs?limit=${limit}`).then((r) => r.runs),
  runsPage: (f: RunFilter) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== "") qs.set(k, String(v));
    return request<{ runs: Run[]; total: number }>("GET", `/api/runs?${qs}`);
  },
  artifacts: (id: string) =>
    request<{ run_dir: string; files: Artifact[]; count: number; total_bytes: number }>("GET", `/api/runs/${id}/artifacts`),
  leftovers: (id: string) => request<{ processes: Leftover[] }>("GET", `/api/runs/${id}/leftovers`),
  killLeftovers: (id: string) =>
    request<{ stopped: string[]; still_alive: string[] }>("POST", `/api/runs/${id}/kill-leftovers`),
  compare: (a: string, b: string) => request<Comparison>("GET", `/api/runs/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
  compareReport: (a: string, b: string, pdbs: string[], format: ReportFormat) =>
    request<{ tool: string; run_id: string; reports: ReportResult[] }>("POST", "/api/runs/compare/report", { a, b, pdbs, format }),
  audit: (f: { action?: string; actor?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== "") qs.set(k, String(v));
    return request<{ entries: AuditEntry[]; total: number; actions: string[] }>("GET", `/api/audit?${qs}`);
  },
  activeRun: () => request<{ run: Run | null }>("GET", "/api/runs/active").then((r) => r.run),
  activeRuns: () => request<{ runs: Run[]; max_runs: number }>("GET", "/api/runs/active"),
  run: (id: string) => request<Run>("GET", `/api/runs/${id}`),
  items: (id: string) => request<{ items: RunItem[]; event_seq: number | null }>("GET", `/api/runs/${id}/items`),
  cancel: (id: string) => request<{ cancelling: boolean }>("POST", `/api/runs/${id}/cancel`),
  itemLog: (id: string, pdb: string, file = 0, tail = 500) =>
    request<{ files: LogFile[]; file: number; lines: string[] }>(
      "GET", `/api/runs/${id}/items/${encodeURIComponent(pdb)}/log?file=${file}&tail=${tail}`),
  runLog: (id: string) => request<{ lines: string[] }>("GET", `/api/runs/${id}/log?tail=1000`),
  /** path: /api/runs/{id}/stats or /api/runs/{id}/items/{pdb}/stats */
  failures: (id: string, pdb: string) =>
    request<FailureDetails>("GET", `/api/runs/${id}/items/${encodeURIComponent(pdb)}/failures`),
  stats: (path: string, after?: number) => request<Stats>("GET", after != null ? `${path}?after=${after}` : path),
};
