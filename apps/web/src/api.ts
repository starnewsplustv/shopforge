export type Length = { value: number | string; unit: "mm" | "cm" | "m" | "in" };
export type Operation =
  | { op: "resize_base"; feature_id: string; axis: "x" | "y"; size: Length; fixed_edge: "-x" | "+x" | "-y" | "+y" }
  | { op: "set_hole_diameter"; feature_id: string; diameter: Length }
  | { op: "move_hole"; feature_id: string; x: Length; y: Length }
  | { op: "set_flange_height"; feature_id: string; height: Length }
  | { op: "set_bend_recipe"; feature_id: string; recipe_id: string; version: number };

export type Feature = {
  id: string; type: "rectangular_base" | "circular_hole" | "edge_flange"; label?: string; edge?: string; angle_deg?: number;
  x_min_mm?: number; y_min_mm?: number; width_mm?: number; height_mm?: number;
  x_mm?: number; y_mm?: number; diameter_mm?: number;
};
export type Flat = { blank_size_mm: [number, number]; blank_extents_mm: number[]; bend_allowance_mm: number; bend_deduction_mm: number; setback_mm: number; recipe: { id: string; version: number } };
export type Profile = { outer_vertices: [number, number][]; circles: { center: [number, number]; radius: number }[]; bend_lines: [[number, number], [number, number], string][] };
export type PartDefinition = { part_id: string; name: string; bend_recipe?: { id: string; version: number }; material: { name: string; thickness_mm: number }; features: Feature[]; constraints: { id: string; feature: string; x_mm: number; y_mm: number; source_measurements?: string[] }[] };
export type LockRow = { constraint_id: string; feature_id: string; locked_x_mm: number; locked_y_mm: number; actual_x_mm: number; actual_y_mm: number; held: boolean };
export type Check = { check: string; passed: boolean };
export type ApiError = { code: string; message: string; feature_id?: string };
export type Revision = {
  id: string; number: number; state: string; part_definition: PartDefinition; lock_report: LockRow[]; checks: Check[];
  artifacts: Record<string, { sha256: string; bytes: number }>; change_set: { operations: Operation[]; dimension_changes: DimChange[]; normalized_inputs: NormInput[] };
  timings_ms: Record<string, number>; created_by: string; created_at: string; flat: Flat | null; profile: Profile | null;
};
export type DimChange = { feature_id: string; field: string; before_mm: number; after_mm: number };
export type NormInput = { operation_index: number; field: string; entered: Length; normalized_mm: number };
export type Preview = {
  id: string; base_revision_id: string; status: string; operations: Operation[]; normalized_inputs: NormInput[];
  dimension_changes: DimChange[]; lock_report: LockRow[]; errors: ApiError[]; checks: Check[] | null;
  artifacts: Record<string, { sha256: string }>; timings_ms: Record<string, number> | null; applied_revision_id: string | null; flat: Flat | null;
};
export type Release = { id: string; status: string; errors: ApiError[]; current: boolean; files: string[]; attempts: number; request_key: string;
  manifest: { files: { kind: string; name: string; sha256: string; bytes: number }[]; flat: Flat | null } | null };
export type Recipe = { id: string; version: number; status: string; material: string; thickness_mm: number };
export type Measurement = { id: string; label: string; entered_text: string; entered_unit: string; normalized_mm: number; tolerance_mm: number | null; source_type: string; verification_status: string };
export type Job = { id: string; asset_label: string; current_revision_id: string | null; your_roles: string[]; measurements: Measurement[]; is_synthetic: boolean;
  recipes: Recipe[]; revisions: { id: string; number: number; state: string; created_by: string; created_at: string }[];
  releases: { id: string; status: string; revision_number: number; current: boolean; published_at: string | null }[] };

export type Anchor = { photo_id: string; u: number; v: number };
export type EvPhoto = { photo_id: string; width: number; height: number; sha256: string; url: string; taken_at: string };
export type EvNote = { note_id: string; kind: "voice" | "text"; text: string | null; transcript: string | null; transcript_status: string | null;
  anchor: Anchor | null; created_at: string; audio?: { url: string; sha256: string; media_type: string } };
export type EvMark = { mark_id: string; kind: string; anchor: Anchor; label: string };
export type EvCapture = { capture_id: string; created_by: string; device: { platform: string; model: string; app_version: string }; started_at: string;
  finalized_at: string; photos: EvPhoto[]; notes: EvNote[]; marked_features: EvMark[] };
export type EvMeasurement = Measurement & { capture_id: string | null; anchor: Anchor | null; mark_ids: string[]; tolerance_text: string | null;
  verified_by: string | null; verified_at: string | null; verification_note: string | null; used_in_revision: boolean; author: string };
export type Evidence = { job_id: string; your_roles: string[]; captures: EvCapture[]; captures_in_progress: number; measurements: EvMeasurement[] };

export type EntryStats = { values: number; median_seconds: number | null; median_edits_before_confirm: number | null;
  verified: number; rejected_by_shop_lead: number; unverified: number };
export type PilotReport = { job: { kind: string; is_synthetic: boolean; asset_label: string }; active_scopes: string[];
  timeline: { measure_to_packet_minutes: number | null; first_packet_revision: number | null };
  entry_comparison: Record<string, EntryStats>; criteria: { item: string; met: boolean; evidence: string | null }[];
  fit_corrections: { action: string; feature_id: string | null; delta_mm: number | null; notes: string | null; reported_by: string }[];
  release_checks: { kind: string; result: string; tool: string | null; checked_by: string }[] };
export type AlignmentCheck = { id: string; revision_number: number; device_id: string; device_model: string; user_id: string; mode: string;
  tracking: string; sightings: number; drift_mm: number; residuals: { reference_id: string; error_mm: number }[]; status: "VERIFIED" | "UNVERIFIED" | "MANUAL";
  reasons: string[]; observed_at: string; max_error_mm: number | null; marker_id: string; marker_version: number; time_to_acquire_ms: number | null };
export type JobMarker = { marker_id: string; version: number; type: string; size_mm: number; placement_note: string; residual_threshold_mm: number;
  reference_points: { id: string; label: string; job_mm: number[] }[] };

export type Proposal = { prompt_id: string; status: "proposal" | "question" | "rejected"; operations: Operation[]; explanation: string; provider: string;
  question?: { text: string; choices: { label: string; operations: Operation[] }[] }; warnings?: string[]; measurements_used?: string[]; errors?: ApiError[] };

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
  createPreview: (jobId: string, base_revision_id: string, operations: Operation[], source: "numeric" | "prompt" = "numeric") =>
    call<Preview>("POST", `/jobs/${jobId}/previews`, { base_revision_id, operations, source }),
  promptProvider: () => call<{ provider: string; enabled: boolean }>("GET", "/prompt-provider"),
  prompt: (jobId: string, base_revision_id: string, text: string, selected_feature_id: string | null) =>
    call<Proposal>("POST", `/jobs/${jobId}/prompt`, { base_revision_id, text, selected_feature_id }),
  apply: (previewId: string) => call<{ revision: Revision }>("POST", `/previews/${previewId}/apply`),
  revisionFile: (jobId: string, revId: string, kind: string) =>
    call<{ url: string; filename: string; sha256: string; bytes: number }>("GET", `/jobs/${jobId}/revisions/${revId}/files/${kind}`),
  review: (jobId: string, revId: string, notes: string) => call<{ review_id: string }>("POST", `/jobs/${jobId}/revisions/${revId}/review`, { notes }),
  release: (revId: string, request_key: string) => call<Release>("POST", `/revisions/${revId}/releases`, { request_key }),
  getRelease: (id: string) => call<Release>("GET", `/releases/${id}`),
  releaseFile: (id: string, kind: string) => call<{ url: string; filename: string; sha256: string }>("GET", `/releases/${id}/files/${kind}`),
  evidence: (jobId: string) => call<Evidence>("GET", `/jobs/${jobId}/evidence`),
  verifyMeasurement: (jobId: string, mid: string, status: "verified" | "rejected", note = "") =>
    call<{ verification_status: string }>("POST", `/jobs/${jobId}/measurements/${encodeURIComponent(mid)}/verification`, { status, note }),
  pilotReport: (jobId: string) => call<PilotReport>("GET", `/jobs/${jobId}/pilot-report`),
  releaseCheck: (releaseId: string, body: { kind: string; result: "pass" | "fail"; tool?: string; notes?: string }) =>
    call<{ check_id: string }>("POST", `/releases/${releaseId}/checks`, body),
  fitCorrection: (jobId: string, body: { release_id: string; action: string; feature_id?: string; delta_mm?: number; notes?: string }) =>
    call<{ id: string }>("POST", `/jobs/${jobId}/fit-corrections`, body),
  alignmentChecks: (jobId: string) => call<{ checks: AlignmentCheck[]; markers: JobMarker[] }>("GET", `/jobs/${jobId}/alignment-checks`),
  previewFile: (previewId: string, kind: string) =>
    call<{ url: string; filename: string; sha256: string }>("GET", `/previews/${previewId}/files/${kind}`),
};

export async function waitForRelease(id: string, timeoutMs = 120000): Promise<Release> {
  const t0 = performance.now();
  for (;;) {
    const r = await api.getRelease(id);
    if (!["queued", "building"].includes(r.status)) return r;
    if (performance.now() - t0 > timeoutMs) throw new Error("release timed out");
    await new Promise((res) => setTimeout(res, 250));
  }
}

export async function waitForPreview(id: string, timeoutMs = 60000): Promise<Preview> {
  const t0 = performance.now();
  for (;;) {
    const p = await api.preview(id);
    if (!["queued", "running"].includes(p.status)) return p;
    if (performance.now() - t0 > timeoutMs) throw new Error("preview timed out");
    await new Promise((r) => setTimeout(r, 150));
  }
}
