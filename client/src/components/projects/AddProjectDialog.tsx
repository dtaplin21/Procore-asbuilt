import { useState, type FormEvent } from "react";
import type { ProjectResponse } from "@shared/schema";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "@/hooks/use-toast";
import { createProject } from "@/lib/api/projects";
import { getErrorMessage } from "@/lib/errors";

type AddProjectDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (project: ProjectResponse) => void;
};

export function AddProjectDialog({
  open,
  onOpenChange,
  onCreated,
}: AddProjectDialogProps) {
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  if (!open) {
    return null;
  }

  function close() {
    if (saving) return;
    setName("");
    setError(null);
    onOpenChange(false);
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Enter a project name.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const project = await createProject(trimmed);
      setName("");
      onOpenChange(false);
      onCreated(project);
    } catch (err) {
      const message = getErrorMessage(err, "Could not create the project.");
      setError(message);
      toast({ title: "Could not create project", description: message, variant: "destructive" });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={close}
      data-testid="add-project-dialog-backdrop"
    >
      <div
        className="w-full max-w-md rounded-xl border border-border bg-card shadow-xl"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="add-project-dialog-title"
        data-testid="add-project-dialog"
      >
        <form onSubmit={handleSubmit}>
          <div className="border-b border-border px-5 py-4">
            <h2 id="add-project-dialog-title" className="text-lg font-semibold">
              Add project
            </h2>
            <p className="mt-1 text-sm text-muted-foreground">
              The project stays empty until you import a master drawing and inspection documents.
            </p>
          </div>
          <div className="space-y-3 px-5 py-4">
            <label className="block text-sm font-medium" htmlFor="add-project-name">
              Project name
            </label>
            <Input
              id="add-project-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              autoFocus
              disabled={saving}
              placeholder="Site name"
              data-testid="add-project-name"
            />
            {error ? (
              <p className="text-sm text-destructive" role="alert" data-testid="add-project-error">
                {error}
              </p>
            ) : null}
          </div>
          <div className="flex justify-end gap-2 border-t border-border px-5 py-4">
            <Button type="button" variant="outline" onClick={close} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" disabled={saving} data-testid="add-project-submit">
              {saving ? "Adding…" : "Add project"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
