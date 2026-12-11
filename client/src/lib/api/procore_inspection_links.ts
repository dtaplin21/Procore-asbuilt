import { apiUrl } from "@/lib/api/base_url";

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
  const res = await fetch(apiUrl(`/api/drawings/${drawingId}/inspection-links`), {
    credentials: "include",
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(detail || `Failed to load Procore links (${res.status})`);
  }
  const data: unknown = await res.json();
  return Array.isArray(data) ? (data as InspectionProcoreLink[]) : [];
}

export async function listDrawingDiscrepancies(
  drawingId: number,
): Promise<InspectionDiscrepancy[]> {
  const res = await fetch(apiUrl(`/api/drawings/${drawingId}/discrepancies`), {
    credentials: "include",
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(detail || `Failed to load discrepancies (${res.status})`);
  }
  const data: unknown = await res.json();
  return Array.isArray(data) ? (data as InspectionDiscrepancy[]) : [];
}

export async function listProjectDiscrepancies(
  projectId: number,
): Promise<InspectionDiscrepancy[]> {
  const res = await fetch(apiUrl(`/api/projects/${projectId}/discrepancies`), {
    credentials: "include",
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(detail || `Failed to load project discrepancies (${res.status})`);
  }
  const data: unknown = await res.json();
  return Array.isArray(data) ? (data as InspectionDiscrepancy[]) : [];
}

export async function resolveDiscrepancy(
  discrepancyId: number,
): Promise<InspectionDiscrepancy> {
  const res = await fetch(apiUrl(`/api/discrepancies/${discrepancyId}/resolve`), {
    method: "POST",
    credentials: "include",
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(detail || `Failed to dismiss discrepancy (${res.status})`);
  }
  return (await res.json()) as InspectionDiscrepancy;
}

export async function triggerProcoreInspectionSync(params?: {
  projectId?: number | null;
  companyId?: number | null;
}): Promise<ProcoreInspectionSyncResult> {
  const qs = new URLSearchParams();
  if (params?.projectId != null) qs.set("project_id", String(params.projectId));
  if (params?.companyId != null) qs.set("company_id", String(params.companyId));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await fetch(apiUrl(`/api/procore/inspection-sync${suffix}`), {
    method: "POST",
    credentials: "include",
  });
  if (!res.ok) {
    let message = `Procore sync failed (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (typeof body?.detail === "string" && body.detail.trim()) {
        message = body.detail;
      }
    } catch {
      /* keep default message */
    }
    throw new Error(message);
  }
  return (await res.json()) as ProcoreInspectionSyncResult;
}
