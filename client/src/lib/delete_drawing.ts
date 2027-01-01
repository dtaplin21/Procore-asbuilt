import type { QueryClient } from "@tanstack/react-query";

import { toast } from "@/hooks/use-toast";
import {
  invalidateProjectDrawingListQueries,
  projectDrawingsQueryKey,
} from "@/lib/api/drawings";
import { deleteProjectDrawing } from "@/lib/api/projects";
import { getErrorMessage } from "@/lib/errors";
import type {
  DrawingCatalogResponse,
  ProjectDrawingsResponse,
} from "@/types/drawing_workspace";

export type DrawingDeleteTarget = {
  id: number;
  name: string;
};

const inFlightDeletes = new Set<string>();

function deleteKey(projectId: number, drawingId: number): string {
  return `${projectId}:${drawingId}`;
}

function drawingDisplayName(drawing: DrawingDeleteTarget): string {
  const trimmed = drawing.name.trim();
  return trimmed.length > 0 ? trimmed : `Drawing ${drawing.id}`;
}

/** Drop a drawing from cached project lists so the UI can move on immediately. */
export function removeDrawingFromCachedLists(
  queryClient: QueryClient,
  projectId: number,
  drawingId: number,
): void {
  queryClient.setQueryData<ProjectDrawingsResponse>(
    projectDrawingsQueryKey(projectId),
    (current) => {
      if (!current) return current;
      return {
        ...current,
        drawings: current.drawings.filter((drawing) => drawing.id !== drawingId),
      };
    },
  );

  queryClient.setQueriesData<DrawingCatalogResponse>(
    { queryKey: ["drawing-catalog", projectId] },
    (current) => {
      if (!current) return current;
      const drawings = current.drawings.filter((drawing) => drawing.id !== drawingId);
      const removed = current.drawings.length - drawings.length;
      return {
        ...current,
        drawings,
        total: Math.max(0, current.total - removed),
      };
    },
  );
}

async function clearDeletedDrawingQueries(
  queryClient: QueryClient,
  projectId: number,
  deletedId: number,
): Promise<void> {
  await Promise.all([
    invalidateProjectDrawingListQueries(queryClient, projectId),
    queryClient.invalidateQueries({
      queryKey: ["drawing-catalog", projectId],
    }),
  ]);
  queryClient.removeQueries({
    predicate: (query) => {
      const key = query.queryKey;
      if (!Array.isArray(key) || key[0] !== "drawing-diffs") return false;
      if (key[1] === "disabled") return false;
      const pid = key[1];
      return pid === projectId || pid === String(projectId);
    },
  });
  queryClient.removeQueries({
    predicate: (query) => {
      const key = query.queryKey;
      if (!Array.isArray(key)) return false;
      if (key[0] === "drawingComparisonWorkspace" && key[1] === projectId) {
        return key[2] === deletedId || key[3] === deletedId;
      }
      return false;
    },
  });
  queryClient.removeQueries({
    predicate: (query) => {
      const first = query.queryKey[0];
      return (
        typeof first === "string" &&
        first.startsWith(`/api/projects/${projectId}/drawings/${deletedId}`)
      );
    },
  });
  await queryClient.removeQueries({
    queryKey: ["drawing-delete-summary", projectId, deletedId],
  });
}

/**
 * Start a drawing delete without holding the confirmation UI open.
 * The request keeps running after the caller returns.
 */
export function startDrawingDelete(options: {
  queryClient: QueryClient;
  projectId: number;
  drawing: DrawingDeleteTarget;
  onDeleteSuccess?: (deletedDrawingId: number) => void | Promise<void>;
}): void {
  const { queryClient, projectId, drawing, onDeleteSuccess } = options;
  const drawingId = drawing.id;
  if (!Number.isFinite(drawingId)) {
    toast({
      title: "Delete failed",
      description: "Invalid drawing.",
      variant: "destructive",
    });
    return;
  }

  const key = deleteKey(projectId, drawingId);
  if (inFlightDeletes.has(key)) return;
  inFlightDeletes.add(key);

  removeDrawingFromCachedLists(queryClient, projectId, drawingId);
  toast({
    title: "Deleting drawing",
    description: `${drawingDisplayName(drawing)} is being removed. You can keep using the site.`,
  });

  void (async () => {
    try {
      await deleteProjectDrawing(projectId, drawingId);
      await clearDeletedDrawingQueries(queryClient, projectId, drawingId);
      await onDeleteSuccess?.(drawingId);
      toast({
        title: "Drawing deleted",
        description: `${drawingDisplayName(drawing)} was removed from this project.`,
      });
    } catch (error) {
      await invalidateProjectDrawingListQueries(queryClient, projectId);
      await queryClient.invalidateQueries({
        queryKey: ["drawing-catalog", projectId],
      });
      toast({
        title: "Delete failed",
        description: getErrorMessage(error, "Delete failed."),
        variant: "destructive",
      });
    } finally {
      inFlightDeletes.delete(key);
    }
  })();
}
