import { describe, expect, it, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";

import InspectionRunsPanel from "@/components/drawing-workspace/inspection_runs_panel";

const runMutate = vi.fn();
const createRunAsync = vi.fn();
const uploadRunEvidenceAsync = vi.fn();
const useInspectionRunsMock = vi.fn();

vi.mock("@/hooks/use-inspection-runs", () => ({
  useInspectionRuns: (...args: unknown[]) => useInspectionRunsMock(...args),
  useRunInspection: () => ({
    mutate: runMutate,
    isPending: false,
  }),
  useCreateInspectionRun: () => ({
    mutateAsync: createRunAsync,
    isPending: false,
  }),
  useUploadInspectionRunEvidence: () => ({
    mutateAsync: uploadRunEvidenceAsync,
    isPending: false,
  }),
  useDeleteInspectionRun: () => ({
    mutate: vi.fn(),
    isPending: false,
  }),
  useReindexInspectionRun: () => ({
    mutate: vi.fn(),
    isPending: false,
    variables: undefined,
  }),
  useRematchInspectionRun: () => ({
    mutate: vi.fn(),
    isPending: false,
    variables: undefined,
  }),
  useDrawingOverlays: () => ({
    data: [
      {
        id: 42,
        master_drawing_id: 10,
        inspection_run_id: 1,
        diff_id: null,
        geometry: { type: "rect", x: 0.1, y: 0.1, width: 0.2, height: 0.2, label: "Final — Roof" },
        status: "fail",
        label: "Final — Roof",
        severity: "high",
        meta: null,
        created_at: "2026-01-01T12:00:00Z",
      },
    ],
    isLoading: false,
  }),
  refreshInspectionWorkspaceQueries: vi.fn(),
}));

const useInspectionMatchStatusMock = vi.fn();

vi.mock("@/hooks/use_inspection_match_status", () => ({
  useInspectionMatchStatus: (
    evidenceId: string,
    options?: { drawingId?: string; runId?: string | null },
  ) => useInspectionMatchStatusMock(evidenceId, options),
}));

const useInspectionRunProgressMock = vi.fn();

vi.mock("@/hooks/use-inspection-run-progress", () => ({
  useInspectionRunProgress: (...args: unknown[]) => useInspectionRunProgressMock(...args),
}));

function renderPanel(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function mockRuns(items: Array<Record<string, unknown>>) {
  useInspectionRunsMock.mockReturnValue({
    data: {
      items,
      total: items.length,
      limit: 50,
      offset: 0,
    },
    isLoading: false,
    isError: false,
  });
}

describe("InspectionRunsPanel", () => {
  beforeEach(() => {
    runMutate.mockClear();
    createRunAsync.mockReset();
    uploadRunEvidenceAsync.mockReset();
    useInspectionMatchStatusMock.mockReturnValue(null);
    useInspectionRunProgressMock.mockReturnValue({
      data: undefined,
      isLoading: false,
    });
    createRunAsync.mockResolvedValue({ id: 7, status: "queued" });
    uploadRunEvidenceAsync.mockResolvedValue({
      evidence_id: 99,
      overlays_created: 0,
      unresolved_count: 0,
      untagged_region_count: 0,
      overlay_ids: [],
    });
    mockRuns([
      {
        id: 1,
        project_id: 2,
        master_drawing_id: 10,
        evidence_id: 5,
        inspection_type: "visual",
        status: "complete",
        started_at: null,
        completed_at: "2026-01-01T12:00:00Z",
        error_message: null,
        created_at: "2026-01-01T12:00:00Z",
        updated_at: "2026-01-01T12:00:00Z",
      },
    ]);
  });

  it("renders runs and upload control", () => {
    renderPanel(
      <InspectionRunsPanel projectId={2} masterDrawingId={10} selectedRunId={1} />
    );

    expect(screen.getByTestId("inspection-runs-panel")).toBeInTheDocument();
    expect(screen.getByTestId("inspection-run-evidence-upload")).toBeInTheDocument();
    expect(screen.getByTestId("inspection-run-row-1")).toBeInTheDocument();
    expect(screen.getByTestId("inspection-run-overlay-list")).toBeInTheDocument();
    expect(screen.getByText("Final — Roof")).toBeInTheDocument();
  });

  it("does not poll placement status for the selected run", () => {
    renderPanel(
      <InspectionRunsPanel projectId={2} masterDrawingId={10} selectedRunId={1} />
    );

    expect(useInspectionMatchStatusMock).not.toHaveBeenCalled();
  });

  it("uploads evidence to the document pipeline for the selected run", async () => {
    const onSelectRun = vi.fn();
    renderPanel(
      <InspectionRunsPanel
        projectId={2}
        masterDrawingId={10}
        selectedRunId={1}
        onSelectRun={onSelectRun}
      />
    );

    const input = screen.getByTestId("inspection-run-evidence-file-input") as HTMLInputElement;
    const file = new File(["pdf"], "report.pdf", { type: "application/pdf" });

    fireEvent.change(input, { target: { files: [file] } });
    fireEvent.click(screen.getByTestId("inspection-run-evidence-rename-confirm"));

    await waitFor(() => {
      expect(uploadRunEvidenceAsync).toHaveBeenCalledWith({
        inspectionRunId: 1,
        file,
        masterDrawingId: 10,
      });
    });

    expect(createRunAsync).not.toHaveBeenCalled();
    expect(onSelectRun).toHaveBeenCalledWith(1);
  });

  it("creates a deferred run when uploading without a selection", async () => {
    renderPanel(<InspectionRunsPanel projectId={2} masterDrawingId={10} selectedRunId={null} />);

    const input = screen.getByTestId("inspection-run-evidence-file-input") as HTMLInputElement;
    const file = new File(["pdf"], "report.pdf", { type: "application/pdf" });

    fireEvent.change(input, { target: { files: [file] } });
    fireEvent.click(screen.getByTestId("inspection-run-evidence-rename-confirm"));

    await waitFor(() => {
      expect(createRunAsync).toHaveBeenCalledWith({
        master_drawing_id: 10,
        skip_pipeline: true,
      });
    });

    await waitFor(() => {
      expect(uploadRunEvidenceAsync).toHaveBeenCalledWith({
        inspectionRunId: 7,
        file,
        masterDrawingId: 10,
      });
    });
  });

  it("shows activity-specific label for processing runs", () => {
    mockRuns([
      {
        id: 2,
        project_id: 2,
        master_drawing_id: 10,
        evidence_id: 8,
        inspection_type: "visual",
        status: "processing",
        activity: "matching",
        started_at: "2026-01-01T12:00:00Z",
        completed_at: null,
        error_message: null,
        created_at: "2026-01-01T12:00:00Z",
        updated_at: "2026-01-01T12:00:00Z",
      },
    ]);

    renderPanel(
      <InspectionRunsPanel projectId={2} masterDrawingId={10} selectedRunId={2} />
    );

    expect(screen.getByText("Matching location on master…")).toBeInTheDocument();
  });

  it("shows coarse progress panel for an active selected run", () => {
    mockRuns([
      {
        id: 2,
        project_id: 2,
        master_drawing_id: 10,
        evidence_id: 8,
        inspection_type: "visual",
        status: "processing",
        activity: "indexing",
        started_at: "2026-01-01T12:00:00Z",
        completed_at: null,
        error_message: null,
        created_at: "2026-01-01T12:00:00Z",
        updated_at: "2026-01-01T12:00:00Z",
      },
    ]);
    useInspectionRunProgressMock.mockReturnValue({
      data: {
        run_id: 2,
        current: { label: "Reading page 4 of 20" },
        steps: [{ id: "reading_pdf", label: "Reading evidence PDF", status: "running" }],
      },
      isLoading: false,
    });

    renderPanel(
      <InspectionRunsPanel projectId={2} masterDrawingId={10} selectedRunId={2} />
    );

    expect(screen.getByTestId("inspection-run-progress-panel")).toBeInTheDocument();
    expect(screen.getByText("Reading page 4 of 20")).toBeInTheDocument();
  });

  it("keeps upload enabled when a deferred queued run has no evidence yet", () => {
    mockRuns([
      {
        id: 327,
        project_id: 2,
        master_drawing_id: 10,
        evidence_id: null,
        inspection_type: null,
        status: "queued",
        started_at: null,
        completed_at: null,
        error_message: null,
        created_at: "2026-01-01T12:00:00Z",
        updated_at: "2026-01-01T12:00:00Z",
      },
      {
        id: 339,
        project_id: 2,
        master_drawing_id: 10,
        evidence_id: 55,
        inspection_type: "visual",
        status: "complete",
        started_at: null,
        completed_at: "2026-01-02T12:00:00Z",
        error_message: null,
        created_at: "2026-01-02T12:00:00Z",
        updated_at: "2026-01-02T12:00:00Z",
      },
    ]);

    renderPanel(
      <InspectionRunsPanel projectId={2} masterDrawingId={10} selectedRunId={339} />
    );

    expect(screen.getByTestId("inspection-run-evidence-upload")).toBeEnabled();
  });
});
