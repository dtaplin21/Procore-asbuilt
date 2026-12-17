import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { toast } from "@/hooks/use-toast";
import { getErrorMessage } from "@/lib/errors";
import { deleteProjectDrawing } from "@/lib/api/projects";
import { invalidateProjectDrawingListQueries } from "@/lib/api/drawings";

type DrawingRow = {
  id: number;
  name: string;
};

export type DeleteDrawingDialogProps = {
  projectId: number;
  drawing: DrawingRow | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /**
   * After cache cleanup; receives the deleted drawing id (for conditional navigation, e.g. workspace route).
   */
  onDeleteSuccess?: (deletedDrawingId: number) => void | Promise<void>;
};

function drawingDisplayName(d: DrawingRow): string {
  const trimmed = d.name.trim();
  return trimmed.length > 0 ? trimmed : `Drawing ${d.id}`;
}

export function DeleteDrawingDialog({
  projectId,
  drawing,
  open,
  onOpenChange,
  onDeleteSuccess,
}: DeleteDrawingDialogProps) {
  const queryClient = useQueryClient();
  const drawingId = drawing?.id;

  const deleteMutation = useMutation({
    mutationFn: async () => {
      if (typeof drawingId !== "number" || !Number.isFinite(drawingId)) {
        throw new Error("Invalid drawing");
      }
      await deleteProjectDrawing(projectId, drawingId);
    },
    onSuccess: async () => {
      if (typeof drawingId !== "number" || !Number.isFinite(drawingId)) {
        onOpenChange(false);
        return;
      }
      const deletedId = drawingId;

      await Promise.all([
        invalidateProjectDrawingListQueries(queryClient, projectId),
        queryClient.invalidateQueries({
          queryKey: ["drawing-catalog", projectId],
        }),
      ]);
      queryClient.removeQueries({
        predicate: (q) => {
          const k = q.queryKey;
          if (!Array.isArray(k) || k[0] !== "drawing-diffs") return false;
          if (k[1] === "disabled") return false;
          const pid = k[1];
          return pid === projectId || pid === String(projectId);
        },
      });
      queryClient.removeQueries({
        predicate: (q) => {
          const k = q.queryKey;
          if (!Array.isArray(k)) return false;
          if (k[0] === "drawingComparisonWorkspace" && k[1] === projectId) {
            return k[2] === deletedId || k[3] === deletedId;
          }
          return false;
        },
      });
      queryClient.removeQueries({
        predicate: (q) => {
          const first = q.queryKey[0];
          return (
            typeof first === "string" &&
            first.startsWith(`/api/projects/${projectId}/drawings/${deletedId}`)
          );
        },
      });
      await queryClient.removeQueries({
        queryKey: ["drawing-delete-summary", projectId, deletedId],
      });

      await onDeleteSuccess?.(deletedId);
      onOpenChange(false);
    },
    onError: (error) => {
      toast({
        title: "Delete failed",
        description: getErrorMessage(error, "Delete failed."),
        variant: "destructive",
      });
    },
  });

  const handleOpenChange = (next: boolean) => {
    if (!next) {
      deleteMutation.reset();
    }
    onOpenChange(next);
  };

  return (
    <AlertDialog open={open} onOpenChange={handleOpenChange}>
      <AlertDialogContent className="max-w-sm" data-testid="delete-drawing-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>Are you sure?</AlertDialogTitle>
          <AlertDialogDescription>
            {drawing ? (
              <>
                <span className="font-medium text-foreground">
                  {drawingDisplayName(drawing)}
                </span>{" "}
                will be permanently deleted from this project.
              </>
            ) : (
              "This drawing will be permanently deleted from this project."
            )}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel
            type="button"
            disabled={deleteMutation.isPending}
            data-testid="delete-drawing-cancel"
          >
            Cancel
          </AlertDialogCancel>
          <Button
            type="button"
            variant="destructive"
            disabled={deleteMutation.isPending || typeof drawingId !== "number"}
            onClick={() => deleteMutation.mutate()}
            data-testid="delete-drawing-confirm"
          >
            {deleteMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin mr-2" />
                Deleting…
              </>
            ) : (
              "Delete"
            )}
          </Button>
        </AlertDialogFooter>
        {deleteMutation.isError ? (
          <p className="text-sm text-red-600" data-testid="delete-drawing-error">
            {getErrorMessage(deleteMutation.error, "Delete failed.")}
          </p>
        ) : null}
      </AlertDialogContent>
    </AlertDialog>
  );
}
