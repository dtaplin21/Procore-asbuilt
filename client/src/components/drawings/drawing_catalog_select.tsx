import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronsUpDown, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { fetchDrawingCatalog } from "@/lib/api/drawings";
import type { DrawingCatalogOrder } from "@/types/drawing_workspace";

const PAGE_SIZE = 40;

type Props = {
  projectId: number;
  selectedDrawingId: number | null;
  selectedName: string | null;
  onSelect: (drawingId: number) => void;
};

export function DrawingCatalogSelect({
  projectId,
  selectedDrawingId,
  selectedName,
  onSelect,
}: Props) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState<DrawingCatalogOrder>("uploaded_desc");

  useEffect(() => {
    const handle = window.setTimeout(() => setQuery(typed.trim()), 200);
    return () => window.clearTimeout(handle);
  }, [typed]);

  const catalogQuery = useQuery({
    queryKey: ["drawing-catalog", projectId, query, order] as const,
    queryFn: () =>
      fetchDrawingCatalog(projectId, { query, limit: PAGE_SIZE, offset: 0, order }),
    enabled: open,
  });

  const drawings = catalogQuery.data?.drawings ?? [];
  const total = catalogQuery.data?.total ?? 0;
  const recentCount = catalogQuery.data?.recentCount ?? 0;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          className="w-full justify-between sm:w-80"
          data-testid="drawing-catalog-trigger"
        >
          <span className="truncate">
            {selectedName ?? "Choose a drawing"}
          </span>
          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-2" align="start">
        <Input
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          placeholder="Search drawings"
          data-testid="drawing-catalog-search"
          autoFocus
        />
        <div className="mt-2 flex gap-1" data-testid="drawing-catalog-order">
          <Button
            type="button"
            size="sm"
            variant={order === "uploaded_asc" ? "secondary" : "ghost"}
            className="flex-1"
            data-testid="drawing-order-first-to-last"
            onClick={() => setOrder("uploaded_asc")}
          >
            First to last
          </Button>
          <Button
            type="button"
            size="sm"
            variant={order === "uploaded_desc" ? "secondary" : "ghost"}
            className="flex-1"
            data-testid="drawing-order-last-to-first"
            onClick={() => setOrder("uploaded_desc")}
          >
            Last to first
          </Button>
        </div>
        <div className="mt-2 max-h-64 overflow-y-auto">
          {catalogQuery.isPending ? (
            <p className="flex items-center gap-2 px-2 py-3 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading drawings…
            </p>
          ) : catalogQuery.isError ? (
            <p className="px-2 py-3 text-sm text-destructive">Could not load drawings.</p>
          ) : drawings.length === 0 ? (
            <p className="px-2 py-3 text-sm text-muted-foreground">No drawings match.</p>
          ) : (
            drawings.map((drawing, index) => (
              <div key={drawing.id}>
                {index === 0 && recentCount > 0 ? (
                  <p className="px-2 pb-1 text-xs text-muted-foreground">Recent</p>
                ) : null}
                {index === recentCount ? (
                  <p className="px-2 pb-1 pt-2 text-xs text-muted-foreground">
                    {order === "uploaded_asc" ? "First uploaded to last" : "Last uploaded to first"}
                  </p>
                ) : null}
                <button
                  type="button"
                  className={`block w-full truncate rounded px-2 py-1.5 text-left text-sm hover:bg-muted ${
                    drawing.id === selectedDrawingId ? "bg-muted font-medium" : ""
                  }`}
                  data-testid={`drawing-catalog-option-${drawing.id}`}
                  onClick={() => {
                    onSelect(drawing.id);
                    setOpen(false);
                  }}
                >
                  {drawing.name}
                </button>
              </div>
            ))
          )}
        </div>
        {total > drawings.length ? (
          <p className="px-2 pt-2 text-xs text-muted-foreground" data-testid="drawing-catalog-more">
            Showing {drawings.length} of {total}. Keep typing to narrow the list.
          </p>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
