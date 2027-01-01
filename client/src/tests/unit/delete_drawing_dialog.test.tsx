import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { DeleteDrawingDialog } from "@/components/drawings/DeleteDrawingDialog";

const mocks = vi.hoisted(() => ({
  deleteProjectDrawing: vi.fn(),
}));

vi.mock("@/lib/api/projects", () => ({
  deleteProjectDrawing: mocks.deleteProjectDrawing,
}));

function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("DeleteDrawingDialog", () => {
  beforeAll(() => {
    class ResizeObserverMock {
      observe() {}
      disconnect() {}
      unobserve() {}
    }
    vi.stubGlobal("ResizeObserver", ResizeObserverMock);
  });

  beforeEach(() => {
    vi.clearAllMocks();
    mocks.deleteProjectDrawing.mockResolvedValue(undefined);
  });

  it("closes immediately when Delete is clicked and finishes the delete in the background", async () => {
    const onOpenChange = vi.fn();
    const onDeleteStarted = vi.fn();
    const onDeleteSuccess = vi.fn();
    let finishDelete: (() => void) | undefined;
    mocks.deleteProjectDrawing.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          finishDelete = resolve;
        }),
    );

    renderWithQuery(
      <DeleteDrawingDialog
        projectId={2}
        drawing={{ id: 101, name: "Floor-1.pdf" }}
        open
        onOpenChange={onOpenChange}
        onDeleteStarted={onDeleteStarted}
        onDeleteSuccess={onDeleteSuccess}
      />
    );

    expect(screen.getByText("Are you sure?")).toBeInTheDocument();
    expect(screen.queryByTestId("delete-drawing-confirm-name")).not.toBeInTheDocument();

    const deleteBtn = screen.getByTestId("delete-drawing-confirm");
    expect(deleteBtn).not.toBeDisabled();
    expect(deleteBtn).toHaveTextContent("Delete");

    fireEvent.click(deleteBtn);

    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(onDeleteStarted).toHaveBeenCalledWith(101);
    expect(mocks.deleteProjectDrawing).toHaveBeenCalledWith(2, 101);
    expect(onDeleteSuccess).not.toHaveBeenCalled();
    expect(screen.queryByText("Deleting…")).not.toBeInTheDocument();

    finishDelete?.();

    await waitFor(() => {
      expect(onDeleteSuccess).toHaveBeenCalledWith(101);
    });
  });

  it("does not delete when Cancel is clicked", () => {
    const onOpenChange = vi.fn();

    renderWithQuery(
      <DeleteDrawingDialog
        projectId={2}
        drawing={{ id: 101, name: "Floor-1.pdf" }}
        open
        onOpenChange={onOpenChange}
      />
    );

    fireEvent.click(screen.getByTestId("delete-drawing-cancel"));
    expect(mocks.deleteProjectDrawing).not.toHaveBeenCalled();
  });
});
