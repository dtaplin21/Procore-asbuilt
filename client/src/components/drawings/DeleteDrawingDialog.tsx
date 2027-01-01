import { useQueryClient } from "@tanstack/react-query";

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
import { startDrawingDelete } from "@/lib/delete_drawing";

type DrawingRow = {
  id: number;
  name: string;
};

export type DeleteDrawingDialogProps = {
  projectId: number;
  drawing: DrawingRow | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Called as soon as Delete is confirmed, before the server finishes. */
  onDeleteStarted?: (deletedDrawingId: number) => void;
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
  onDeleteStarted,
  onDeleteSuccess,
}: DeleteDrawingDialogProps) {
  const queryClient = useQueryClient();
  const drawingId = drawing?.id;

  const handleConfirm = () => {
    if (!drawing || typeof drawingId !== "number" || !Number.isFinite(drawingId)) {
      return;
    }
    const target = drawing;
    onOpenChange(false);
    onDeleteStarted?.(target.id);
    startDrawingDelete({
      queryClient,
      projectId,
      drawing: target,
      onDeleteSuccess,
    });
  };

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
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
          <AlertDialogCancel type="button" data-testid="delete-drawing-cancel">
            Cancel
          </AlertDialogCancel>
          <Button
            type="button"
            variant="destructive"
            disabled={typeof drawingId !== "number"}
            onClick={handleConfirm}
            data-testid="delete-drawing-confirm"
          >
            Delete
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
