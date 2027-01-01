import { useMutation, useQuery, useQueryClient, type Query } from "@tanstack/react-query";
import type {
  DrawingOverlay,
  InspectionRun,
  InspectionRunListResponse,
  InspectionRunEvidenceUploadResponse,
  RunInspectionRequest,
} from "@shared/schema";

import {
  createInspectionRun,
  refreshInspectionWorkspaceQueries,
  uploadInspectionRunEvidence,
} from "@/lib/api/inspection_runs";
import {
  deleteInspectionRun,
  reindexInspectionRun,
  rematchInspectionRun,
  reprocessInspectionRun,
} from "@/lib/api/inspections";
import { invalidateProjectDrawingListQueries } from "@/lib/api/drawings";
import {
  fetchDrawingOverlays,
  invalidateOverlaysForRun,
  overlaysQueryKey,
} from "@/lib/api/overlays";
import { requestJson, resolveFetchUrl } from "@/lib/api/http";

export type InspectionRunsFilters = {
  masterDrawingId?: number | null;
  status?: string | null;
  limit?: number | null;
};

/** Canonical GET path for inspection runs — shared by sidebar, writeback, and invalidation. */
export function buildInspectionRunsUrl(
  projectId: number,
  filters?: InspectionRunsFilters
): string {
  const params = new URLSearchParams();
  if (filters?.masterDrawingId != null) {
    params.set("master_drawing_id", String(filters.masterDrawingId));
  }
  if (filters?.status) {
    params.set("status", filters.status);
  }
  if (filters?.limit != null) {
    params.set("limit", String(filters.limit));
  }
  const query = params.toString();
  return `/api/projects/${projectId}/inspections/runs${query ? `?${query}` : ""}`;
}

/** React Query key for inspection runs list queries. */
export function inspectionRunsQueryKey(
  projectId: number,
  filters?: InspectionRunsFilters
): readonly [string] {
  return [buildInspectionRunsUrl(projectId, filters)];
}

export async function fetchInspectionRuns(
  projectId: number,
  filters?: InspectionRunsFilters
): Promise<InspectionRunListResponse> {
  return requestJson<InspectionRunListResponse>(
    buildInspectionRunsUrl(projectId, filters)
  );
}

export async function fetchInspectionRun(
  projectId: number,
  runId: number,
): Promise<InspectionRun> {
  return requestJson<InspectionRun>(
    `/api/projects/${projectId}/inspections/runs/${runId}`,
  );
}

export function useInspectionRun(projectId: number | null, runId: number | null) {
  return useQuery<InspectionRun>({
    queryKey: ["inspection-run", projectId, runId],
    queryFn: () => fetchInspectionRun(projectId as number, runId as number),
    enabled: projectId != null && runId != null && projectId > 0 && runId > 0,
  });
}

export function useInspectionRuns(
  projectId: number | null,
  filters?: InspectionRunsFilters,
  options?: {
    refetchInterval?:
      | number
      | false
      | ((
          query: Query<InspectionRunListResponse, Error>
        ) => number | false | undefined);
  }
) {
  const url =
    projectId != null ? buildInspectionRunsUrl(projectId, filters) : "";

  return useQuery<InspectionRunListResponse>({
    queryKey: [url],
    queryFn: () => fetchInspectionRuns(projectId as number, filters),
    enabled: !!projectId && !!url,
    refetchInterval: options?.refetchInterval,
  });
}

/**
 * Legacy LLM inspection mapping pipeline (POST /inspections/runs with evidence_id).
 */
export function useRunInspection(projectId: string | null) {
  const queryClient = useQueryClient();

  return useMutation<InspectionRun, Error, RunInspectionRequest>({
    mutationFn: async (body) => {
      if (!projectId) {
        throw new Error("Project required");
      }
      return requestJson<InspectionRun>(`/api/projects/${projectId}/inspections/runs`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": crypto.randomUUID(),
        },
        body: JSON.stringify({
          master_drawing_id: body.master_drawing_id,
          evidence_id: body.evidence_id ?? null,
          inspection_type: body.inspection_type ?? null,
          skip_pipeline: body.skip_pipeline ?? true,
        }),
      });
    },
    onSuccess: (_, variables) => {
      if (projectId) {
        const pid = Number(projectId);
        void refreshInspectionWorkspaceQueries(
          queryClient,
          pid,
          variables.master_drawing_id
        );
      }
    },
  });
}

export function useCreateInspectionRun(projectId: number | null) {
  return useMutation<InspectionRun, Error, RunInspectionRequest>({
    mutationFn: (body) => {
      if (projectId == null) {
        throw new Error("Project required");
      }
      return createInspectionRun(projectId, body);
    },
  });
}

export type UploadInspectionRunEvidenceVariables = {
  inspectionRunId: number;
  file: File;
  masterDrawingId: number;
};

/**
 * Document pipeline upload: POST .../inspections/runs/{run_id}/evidence
 */
export function useUploadInspectionRunEvidence(projectId: number | null) {
  const queryClient = useQueryClient();

  return useMutation<
    InspectionRunEvidenceUploadResponse,
    Error,
    UploadInspectionRunEvidenceVariables
  >({
    mutationFn: async ({ inspectionRunId, file, masterDrawingId }) => {
      if (projectId == null) {
        throw new Error("Project required");
      }
      return uploadInspectionRunEvidence(
        projectId,
        inspectionRunId,
        file,
        masterDrawingId,
      );
    },
    onSuccess: (_, variables) => {
      if (projectId != null) {
        invalidateOverlaysForRun(
          queryClient,
          String(variables.masterDrawingId),
          String(variables.inspectionRunId),
        );
        void refreshInspectionWorkspaceQueries(
          queryClient,
          projectId,
          variables.masterDrawingId,
        );
      }
    },
  });
}

export { overlaysQueryKey };

export interface UseDrawingOverlaysOptions {
  projectId: string | undefined;
  drawingId: string | undefined;
  /** Specific run to show overlays for. If omitted/null, no overlays load. */
  runId?: string | null;
  enabled?: boolean;
}

export function useDrawingOverlays({
  projectId,
  drawingId,
  runId,
  enabled = true,
}: UseDrawingOverlaysOptions) {
  return useQuery<DrawingOverlay[]>({
    queryKey: overlaysQueryKey(drawingId ?? "", runId),
    queryFn: () => {
      if (!projectId || !drawingId || !runId) {
        return Promise.resolve([]);
      }
      return fetchDrawingOverlays({
        projectId,
        drawingId,
        inspectionRunId: runId,
      });
    },
    enabled: enabled && Boolean(projectId && drawingId),
    staleTime: 60_000,
  });
}

export function useInvalidateOverlaysForRun() {
  const queryClient = useQueryClient();
  return (drawingId: string, runId: string) => {
    invalidateOverlaysForRun(queryClient, drawingId, runId);
  };
}

function invalidateAfterInspectionPipelineJob(
  queryClient: ReturnType<typeof useQueryClient>,
  projectId: number,
) {
  void queryClient.invalidateQueries({
    predicate: (query) => {
      const key = query.queryKey[0];
      return (
        typeof key === "string" &&
        (key.includes(`/api/projects/${projectId}/inspections/runs`) ||
          key.includes("drawing-overlays") ||
          key.includes("inspection-match-status"))
      );
    },
  });
  void queryClient.invalidateQueries({
    queryKey: [`/api/projects/${projectId}/evidence`],
  });
}

function useInspectionRunPipelineJob(
  projectId: number | null,
  mutateFn: (projectId: string, runId: string) => Promise<unknown>,
) {
  const queryClient = useQueryClient();

  return useMutation<unknown, Error, number>({
    mutationFn: async (runId) => {
      if (projectId == null) {
        throw new Error("Project required");
      }
      return mutateFn(String(projectId), String(runId));
    },
    onSuccess: () => {
      if (projectId != null) {
        invalidateAfterInspectionPipelineJob(queryClient, projectId);
      }
    },
  });
}

export function useReindexInspectionRun(projectId: number | null) {
  return useInspectionRunPipelineJob(projectId, reindexInspectionRun);
}

export function useRematchInspectionRun(projectId: number | null) {
  return useInspectionRunPipelineJob(projectId, rematchInspectionRun);
}

export function useReprocessInspectionRun(projectId: number | null) {
  return useInspectionRunPipelineJob(projectId, reprocessInspectionRun);
}

export function useDeleteInspectionRun(projectId: number | null) {
  const queryClient = useQueryClient();

  return useMutation<void, Error, number>({
    mutationFn: async (runId) => {
      if (projectId == null) {
        throw new Error("Project required");
      }
      await deleteInspectionRun(String(projectId), String(runId));
    },
    onMutate: async (runId) => {
      if (projectId == null) return;
      await queryClient.cancelQueries({
        predicate: (query) => {
          const key = query.queryKey[0];
          return (
            typeof key === "string" &&
            key.includes(`/api/projects/${projectId}/inspections/runs`)
          );
        },
      });
      queryClient.setQueriesData<InspectionRunListResponse>(
        {
          predicate: (query) => {
            const key = query.queryKey[0];
            return (
              typeof key === "string" &&
              key.includes(`/api/projects/${projectId}/inspections/runs`) &&
              !key.includes(`/inspections/runs/`)
            );
          },
        },
        (current) => {
          if (!current) return current;
          const items = current.items.filter((run) => run.id !== runId);
          const removed = current.items.length - items.length;
          return {
            ...current,
            items,
            total: Math.max(0, current.total - removed),
          };
        },
      );
    },
    onSuccess: () => {
      if (projectId != null) {
        void queryClient.invalidateQueries({
          predicate: (query) => {
            const key = query.queryKey[0];
            return (
              typeof key === "string" &&
              key.includes(`/api/projects/${projectId}/inspections/runs`)
            );
          },
        });
        void queryClient.invalidateQueries({
          queryKey: [`/api/projects/${projectId}/evidence`],
        });
        void invalidateProjectDrawingListQueries(queryClient, projectId);
      }
    },
    onError: () => {
      if (projectId != null) {
        void queryClient.invalidateQueries({
          predicate: (query) => {
            const key = query.queryKey[0];
            return (
              typeof key === "string" &&
              key.includes(`/api/projects/${projectId}/inspections/runs`)
            );
          },
        });
      }
    },
  });
}
