export type Length = { value: number | string; unit: "mm" | "cm" | "m" | "in" };
export type Operation =
  | { op: "resize_base"; feature_id: string; axis: "x" | "y"; size: Length; fixed_edge: "-x" | "+x" | "-y" | "+y" }
  | { op: "set_hole_diameter"; feature_id: string; diameter: Length }
  | { op: "move_hole"; feature_id: string; x: Length; y: Length };

export type Feature = {
  id: string; type: "rectangular_base" | "circular_hole"; label?: string;
  x_min_mm?: number; y_min_mm?: number; width_mm?: number; height_mm?: number;
  x_mm?: number; y_mm?: number; diameter_mm?: number;
};
export type PartDefinition = { part_id: string; name: string; material: { name: string; thickness_mm: number }; features: Feature[]; constraints: { id: string; feature: string; x_mm: number; y_mm: number; source_measurements?: string[] }[] };
export type LockRow = { constraint_id: string; feature_id: string; locked_x_mm: number; locked_y_mm: number; actual_x_mm: number; actual_y_mm: number; held: boolean };
export type Check = { check: string; passed: boolean };
export type ApiError = { code: string; message: string; feature_id?: string };
export type Revision = {
  id: string; number: number; state: string; part_definition: PartDefinition; lock_report: LockRow[]; checks: Check[];
  artifacts: Record<string, { sha256: string; bytes: number }>; change_set: { operations: Operation[]; dimension_changes: DimChange[]; normalized_inputs: NormInput[] };
  timings_ms: Record<string, number>; created_by: string; created_at: string;
};
export type DimChange = { feature_id: string; field: string; before_mm: number; after_mm: number };
export type NormInput = { operation_index: number; field: string; entered: Length; normalized_mm: number };
export type Preview = {
  id: string; base_revision_id: string; status: string; operations: Operation[]; normalized_inputs: NormInput[];
  dimension_changes: DimChange[]; lock_report: LockRow[]; errors: ApiError[]; checks: Check[] | null;
  artifacts: Record<string, { sha256: string }>; timings_ms: Record<string, number> | null; applied_revision_id: string | null;
};
export type Measurement = { id: string; label: string; entered_text: string; entered_unit: string; normalized_mm: number; tolerance_mm: number | null; source_type: string; verification_status: string };
export type Job = { id: string; asset_label: string; current_revision_id: string | null; your_roles: string[]; measurements: Measurement[]; revisions: { id: string; number: number; created_by: string; created_at: string }[] };

export class HttpError extends Error {
  constructor(public status: number, public body: any) { super(body?.message ?? `HTTP ${status}`); }
}

export function getToken(): string { return localStorage.getItem("shopforge.token") ?? "dev-fabricator"; }
export function setToken(t: string) { localStorage.setItem("shopforge.token", t); }

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method, headers: { Authorization: `Bearer ${getToken()}`, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new HttpError(res.status, data);
  return data as T;
}

export const api = {
  jobs: () => call<{ id: string; asset_label: string }[]>("GET", "/jobs"),
  job: (id: string) => call<Job>("GET", `/jobs/${id}`),
  revision: (jobId: string, revId: string) => call<Revision>("GET", `/jobs/${jobId}/revisions/${revId}`),
  preview: (id: string) => call<Preview>("GET", `/previews/${id}`),
  createPreview: (jobId: string, base_revision_id: string, operations: Operation[]) =>
    call<Preview>("POST", `/jobs/${jobId}/previews`, { base_revision_id, operations, source: "numeric" }),
  apply: (previewId: string) => call<{ revision: Revision }>("POST", `/previews/${previewId}/apply`),
  revisionFile: (jobId: string, revId: string, kind: string) =>
    call<{ url: string; filename: string; sha256: string; bytes: number }>("GET", `/jobs/${jobId}/revisions/${revId}/files/${kind}`),
  previewFile: (previewId: string, kind: string) =>
    call<{ url: string; filename: string; sha256: string }>("GET", `/previews/${previewId}/files/${kind}`),
};

export async function waitForPreview(id: string, timeoutMs = 60000): Promise<Preview> {
  const t0 = performance.now();
  for (;;) {
    const p = await api.preview(id);
    if (!["queued", "running"].includes(p.status)) return p;
    if (performance.now() - t0 > timeoutMs) throw new Error("preview timed out");
    await new Promise((r) => setTimeout(r, 150));
  }
}
