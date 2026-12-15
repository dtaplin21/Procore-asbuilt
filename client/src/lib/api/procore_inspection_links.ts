import { requestJson } from "@/lib/api/http";

export interface InspectionProcoreLink {
  id: number;
  projectId: number | null;
  drawingId: number | null;
  markupId: number | null;
  appInspectionNumber: string;
  procoreProjectId: string | null;
  procoreInspectionId: string | null;
  procoreInspectionName: string | null;
  procoreUrl: string | null;
  matchStatus: "matched" | "unmatched" | "ambiguous" | "error" | string;
  matchConfidence: number | null;
  matchMethod: string | null;
  matchReason: string | null;
  lastSyncedAt: string;
}

export interface InspectionDiscrepancy {
  id: number;
  companyId: number;
  projectId: number | null;
  drawingId: number | null;
  markupId: number | null;
  procoreAccountInspectionId: number | null;
  appInspectionNumber: string | null;
  discrepancyType:
    | "status_mismatch"
    | "missing_asbuilt"
    | "unmatched_in_procore"
    | "notes_conflict"
    | string;
  severity: "high" | "medium" | "low" | string;
  title: string;
  details: string;
  asbuiltStatus: string | null;
  procoreStatus: string | null;
  procoreUrl: string | null;
  status: "open" | "resolved" | string;
  detectedAt: string;
  updatedAt: string;
}

export interface ProcoreInspectionSyncResult {
  company_id: number;
  projects_scanned: number;
  inspections_synced: number;
  rag_documents_indexed?: number;
  links_total: number;
  links_matched: number;
  links_unmatched: number;
  discrepancies_open?: number;
  discrepancies_resolved?: number;
  errors: string[];
  synced_at: string;
}

export function isSafeHttpUrl(url: string | null | undefined): url is string {
  if (!url || typeof url !== "string") return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

export async function listDrawingInspectionLinks(
  drawingId: number,
): Promise<InspectionProcoreLink[]> {
  const data = await requestJson<unknown>(`/api/drawings/${drawingId}/inspection-links`);
  return Array.isArray(data) ? (data as InspectionProcoreLink[]) : [];
}

export async function listDrawingDiscrepancies(
  drawingId: number,
): Promise<InspectionDiscrepancy[]> {
  const data = await requestJson<unknown>(`/api/drawings/${drawingId}/discrepancies`);
  return Array.isArray(data) ? (data as InspectionDiscrepancy[]) : [];
}

export async function listProjectDiscrepancies(
  projectId: number,
): Promise<InspectionDiscrepancy[]> {
  const data = await requestJson<unknown>(`/api/projects/${projectId}/discrepancies`);
  return Array.isArray(data) ? (data as InspectionDiscrepancy[]) : [];
}

export async function resolveDiscrepancy(
  discrepancyId: number,
): Promise<InspectionDiscrepancy> {
  return requestJson<InspectionDiscrepancy>(`/api/discrepancies/${discrepancyId}/resolve`, {
    method: "POST",
  });
}

export async function triggerProcoreInspectionSync(params?: {
  projectId?: number | null;
  companyId?: number | null;
}): Promise<ProcoreInspectionSyncResult> {
  const qs = new URLSearchParams();
  if (params?.projectId != null) qs.set("project_id", String(params.projectId));
  if (params?.companyId != null) qs.set("company_id", String(params.companyId));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<ProcoreInspectionSyncResult>(`/api/procore/inspection-sync${suffix}`, {
    method: "POST",
  });
}
