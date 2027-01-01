import { test, expect, type Page } from '@playwright/test';

if (process.env.PLAYWRIGHT_CHROME_BIN) {
  test.use({ launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROME_BIN } });
}

const RUN_ID = 15;
const INSPECTION_TYPE = 'Civil';
const OBJECTS_URL = `/objects?projectId=1&drawingId=10&run=${RUN_ID}&inspectionType=civil`;

const SAMPLE_RUN = {
  id: RUN_ID,
  project_id: 1,
  master_drawing_id: 10,
  evidence_id: null,
  inspection_type: 'Final',
  status: 'complete',
  procore_inspection_id: null,
  started_at: null,
  completed_at: null,
  error_message: null,
  created_at: '2026-12-10T00:00:00Z',
  updated_at: '2026-12-10T00:00:00Z',
};

/** Valid 800x600 SVG served as image/svg+xml so the drawing sheet has real dimensions in Chromium. */
const SHEET_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="600" viewBox="0 0 800 600">
  <rect width="800" height="600" fill="#ffffff" stroke="#cbd5e1" stroke-width="4"/>
  <line x1="80" y1="150" x2="720" y2="150" stroke="#0f172a" stroke-width="3"/>
  <line x1="80" y1="350" x2="720" y2="350" stroke="#0f172a" stroke-width="3"/>
</svg>`;

interface StoredMarkup {
  id: number;
  drawingId: number;
  page: number;
  kind: string;
  points: [number, number][];
  label: string | null;
  inspectionType: string | null;
  status: string | null;
  color: string | null;
  createdBy: string;
  createdAt: string;
  updatedAt: string;
  inspectionRunId: number | null;
  inspectionLayerId?: number | null;
  isInspectionHighlight: boolean;
}

async function setupObjectsMocks(page: Page) {
  let nextMarkupId = 1;
  const markups: StoredMarkup[] = [];
  const createdPayloads: Array<Record<string, unknown>> = [];
  const patchedPayloads: Array<{ id: number; body: Record<string, unknown> }> = [];
  const deletedIds: number[] = [];

  // CI serves the Vite app without the Python API. A failed session check
  // makes the client treat auth as required and render Sign in instead of the drawing.
  await page.route(/\/api\/auth\/session(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        auth_required: false,
        authenticated: false,
        user: null,
        companies: [],
      },
    }),
  );

  await page.route(/\/api\/procore\/session(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        connected: false,
        procore_user_id: null,
        active_company_id: null,
      },
    }),
  );

  await page.route(/\/api\/objects(?:\?.*)?$/, (route) => route.fulfill({ json: [] }));

  await page.route(/\/api\/projects\/1\/dashboard\/summary(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        project: {
          id: 1,
          name: 'Demo Tower A',
          company_id: 1,
          masterDrawingId: 10,
        },
        masterDrawing: {
          id: 10,
          name: 'Master.pdf',
          updated_at: '2026-12-10T00:00:00Z',
        },
        company_context: { project_company_id: 1, matches_active_company: true },
        sync_health: { connected: false, sync_status: 'idle' },
        kpis: {
          total_findings: 0,
          open_findings: 0,
          drawings_count: 1,
          evidence_count: 0,
          inspections_count: 1,
        },
      },
    }),
  );

  await page.route(/\/api\/projects(\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        items: [{ id: 1, company_id: 1, name: 'Demo Tower A', status: 'active' }],
        total: 1,
      },
    }),
  );

  await page.route(/\/api\/projects\/1\/drawings(\?.*)?$/, (route) =>
    route.fulfill({
      json: {
        drawings: [
          {
            id: 10,
            projectId: 1,
            name: 'Master.pdf',
            source: 'upload',
            processingStatus: 'ready',
            processingError: null,
            pageCount: 1,
            activePage: 1,
            fileUrl: '/api/projects/1/drawings/10/pages/1/image',
            sourceFileUrl: null,
            widthPx: 800,
            heightPx: 600,
          },
        ],
      },
    }),
  );

  await page.route(/\/api\/projects\/1\/drawings\/10$/, (route) =>
    route.fulfill({
      json: {
        id: 10,
        projectId: 1,
        name: 'Master.pdf',
        source: 'upload',
        processingStatus: 'ready',
        processingError: null,
        pageCount: 1,
        activePage: 1,
        fileUrl: '/api/projects/1/drawings/10/pages/1/image',
        sourceFileUrl: null,
        widthPx: 800,
        heightPx: 600,
      },
    }),
  );

  await page.route(/\/api\/projects\/1\/drawings\/10\/pages\/1\/image/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'image/svg+xml',
      body: SHEET_SVG,
    }),
  );

  await page.route(/\/api\/projects\/1\/drawings\/10\/index-status/, (route) =>
    route.fulfill({
      json: { index_status: 'ready', index_error: null },
    }),
  );

  await page.route(/\/api\/projects\/1\/drawings\/10\/overlays/, (route) =>
    route.fulfill({ json: [] }),
  );

  await page.route(/\/api\/projects\/1\/drawings\/10\/region-inspection-summary/, (route) =>
    route.fulfill({ json: [] }),
  );

  await page.route(/\/api\/projects\/1\/inspections\/runs\/15(?:\?.*)?$/, (route) =>
    route.fulfill({ json: SAMPLE_RUN }),
  );

  await page.route(/\/api\/projects\/1\/inspections\/runs(?:\?.*)?$/, (route) =>
    route.fulfill({
      json: { items: [SAMPLE_RUN], total: 1, limit: 100, offset: 0 },
    }),
  );

  await page.route(/\/api\/drawings\/10\/inspection-links(?:\?.*)?$/, (route) =>
    route.fulfill({ json: [] }),
  );

  await page.route(/\/api\/drawings\/10\/discrepancies(?:\?.*)?$/, (route) =>
    route.fulfill({ json: [] }),
  );

  await page.route(/\/api\/projects\/1\/discrepancies(?:\?.*)?$/, (route) =>
    route.fulfill({ json: [] }),
  );

  await page.route(/\/api\/drawings\/10\/markups\/summary/, (route) =>
    route.fulfill({ json: [] }),
  );

  await page.route(/\/api\/markups\/(\d+)\/pieces(?:\?.*)?$/, async (route) => {
    const req = route.request();
    const match = req.url().match(/\/api\/markups\/(\d+)\/pieces/);
    const id = match ? Number(match[1]) : -1;
    if (req.method() !== 'PUT') {
      await route.continue();
      return;
    }
    const body = req.postDataJSON() as { pieces?: [number, number][][] };
    const pieces = body.pieces ?? [];
    const row = markups.find((m) => m.id === id);
    if (!row) {
      await route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: 'markup not found' } } });
      return;
    }
    if (pieces.length === 0) {
      const idx = markups.findIndex((m) => m.id === id);
      if (idx >= 0) markups.splice(idx, 1);
      deletedIds.push(id);
      await route.fulfill({ json: [] });
      return;
    }
    row.points = pieces[0];
    patchedPayloads.push({ id, body: { pieces } });
    const saved = [row];
    for (const extra of pieces.slice(1)) {
      const piece = {
        ...row,
        id: nextMarkupId++,
        points: extra,
      };
      markups.push(piece);
      saved.push(piece);
    }
    await route.fulfill({ json: saved });
  });

  await page.route(/\/api\/drawings\/10\/markups\/batch$/, async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue();
      return;
    }
    const body = route.request().postDataJSON() as { markups?: Array<Record<string, unknown>> };
    const created: StoredMarkup[] = [];
    for (const item of body.markups ?? []) {
      createdPayloads.push(item);
      const row: StoredMarkup = {
        id: nextMarkupId++,
        drawingId: 10,
        page: Number(item.page ?? 1),
        kind: String(item.kind ?? 'polyline'),
        points: item.points as [number, number][],
        label: (item.label as string | null) ?? null,
        inspectionType: (item.inspection_type as string | null) ?? INSPECTION_TYPE,
        status: (item.status as string | null) ?? null,
        color: (item.color as string | null) ?? null,
        createdBy: 'inspector',
        createdAt: '2026-12-10T00:00:00Z',
        updatedAt: '2026-12-10T00:00:00Z',
        inspectionRunId: item.inspection_run_id == null ? null : Number(item.inspection_run_id),
        inspectionLayerId: 1,
        isInspectionHighlight: Boolean(item.is_inspection_highlight),
      };
      markups.push(row);
      created.push(row);
    }
    await route.fulfill({ status: 201, json: created });
  });

  await page.route(/\/api\/drawings\/10\/markups(\?.*)?$/, async (route) => {
    const req = route.request();
    if (req.method() === 'GET') {
      await route.fulfill({ json: markups });
      return;
    }
    if (req.method() === 'POST') {
      const body = req.postDataJSON() as Record<string, unknown>;
      createdPayloads.push(body);
      const row: StoredMarkup = {
        id: nextMarkupId++,
        drawingId: 10,
        page: Number(body.page ?? 1),
        kind: String(body.kind ?? 'polyline'),
        points: body.points as [number, number][],
        label: (body.label as string | null) ?? null,
        inspectionType: (body.inspection_type as string | null) ?? INSPECTION_TYPE,
        status: (body.status as string | null) ?? null,
        color: (body.color as string | null) ?? null,
        createdBy: 'inspector',
        createdAt: '2026-12-10T00:00:00Z',
        updatedAt: '2026-12-10T00:00:00Z',
        inspectionRunId: body.inspection_run_id == null ? null : Number(body.inspection_run_id),
        inspectionLayerId: 1,
        isInspectionHighlight: Boolean(body.is_inspection_highlight),
      };
      markups.push(row);
      await route.fulfill({ status: 201, json: row });
      return;
    }
    await route.continue();
  });

  await page.route(/\/api\/markups\/(\d+)(?:\?.*)?$/, async (route) => {
    const req = route.request();
    const match = req.url().match(/\/api\/markups\/(\d+)/);
    const id = match ? Number(match[1]) : -1;
    if (req.method() === 'PATCH') {
      const body = req.postDataJSON() as Record<string, unknown>;
      patchedPayloads.push({ id, body });
      const row = markups.find((m) => m.id === id);
      if (row && Array.isArray(body.points)) {
        row.points = body.points as [number, number][];
      }
      await route.fulfill({ status: 200, json: row ?? {} });
      return;
    }
    if (req.method() === 'DELETE') {
      deletedIds.push(id);
      const idx = markups.findIndex((m) => m.id === id);
      if (idx >= 0) markups.splice(idx, 1);
      await route.fulfill({ status: 204, body: '' });
      return;
    }
    await route.continue();
  });

  return { markups, createdPayloads, patchedPayloads, deletedIds };
}

test.describe('Full-screen inspection line highlighting E2E', () => {
  test('traces lines in full screen without panning, erases accidental stroke, validates & saves modal, and persists across reload', async ({
    page,
  }) => {
    const state = await setupObjectsMocks(page);

    await page.goto(OBJECTS_URL);
    await expect(page.getByTestId('drawing-viewer-image')).toBeVisible({ timeout: 10000 });

    // Enter full screen mode
    await page.getByRole('button', { name: 'Full view' }).first().click();
    const frame = page.getByTestId('pan-zoom-frame');
    await expect(frame).toHaveAttribute('data-fullscreen', 'true');

    // Colors, Highlight, Erase, Undo, Save must be visible inside full screen
    const toolbar = frame.getByTestId('inspection-highlight-toolbar');
    await expect(toolbar).toBeVisible();
    await expect(toolbar.getByTestId('highlight-color-orange')).toBeVisible();
    await expect(toolbar.getByTestId('highlight-color-blue')).toBeVisible();
    await expect(toolbar.getByTestId('highlight-erase-button')).toBeVisible();
    await expect(toolbar.getByTestId('highlight-save-button')).toBeVisible();

    const layer = frame.getByTestId('touch-highlight-layer');
    const content = frame.getByTestId('pan-zoom-content');
    const transformBefore = await content.evaluate((el) => (el as HTMLElement).style.transform);

    // Choose Orange and trace the top horizontal line across the sheet
    await toolbar.getByTestId('highlight-color-orange').click();
    await expect(layer).toHaveAttribute('data-armed', 'true');

    const box = await layer.boundingBox();
    expect(box).not.toBeNull();
    if (!box) return;

    const topY = box.y + box.height * 0.25;
    const bottomY = box.y + box.height * 0.65;
    const startX = box.x + box.width * 0.15;
    const endX = box.x + box.width * 0.85;

    await page.mouse.move(startX, topY);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.5, topY, { steps: 6 });
    await page.mouse.move(endX, topY, { steps: 6 });
    await page.mouse.up();

    // Verify traced line appeared in Orange at slimmer width (18) and PanZoomContainer did NOT pan
    const firstStroke = frame.getByTestId('draft-highlight-draft-1');
    await expect(firstStroke).toBeAttached();
    await expect(firstStroke).toHaveAttribute('stroke', '#F97316');
    await expect(firstStroke).toHaveAttribute('stroke-width', '18');
    const transformAfter = await content.evaluate((el) => (el as HTMLElement).style.transform);
    expect(transformAfter).toBe(transformBefore);

    // Choose Blue and trace an accidental second line near bottomY
    await toolbar.getByTestId('highlight-color-blue').click();
    await page.mouse.move(startX, bottomY);
    await page.mouse.down();
    await page.mouse.move(endX, bottomY, { steps: 8 });
    await page.mouse.up();

    const secondStroke = frame.getByTestId('draft-highlight-draft-2');
    await expect(secondStroke).toBeAttached();
    await expect(secondStroke).toHaveAttribute('stroke', '#3B82F6');
    await expect(toolbar.getByTestId('highlight-unsaved-count')).toHaveText('2 unsaved strokes');

    // Switch to Erase mode and touch ONLY the middle of the Blue line -> splits into 2 Blue pieces (3 total strokes)
    await toolbar.getByTestId('highlight-erase-button').click();
    await expect(layer).toHaveAttribute('data-erasing', 'true');
    await page.mouse.move(box.x + box.width * 0.5, bottomY);
    await page.mouse.down();
    await page.mouse.up();

    // Only the touched middle was erased: Orange + 2 remaining Blue halves = 3 unsaved strokes
    await expect(firstStroke).toBeAttached();
    await expect(toolbar.getByTestId('highlight-unsaved-count')).toHaveText('3 unsaved strokes');

    // Undo the two remaining Blue pieces so only Orange is saved
    await toolbar.getByTestId('highlight-undo-button').click();
    await toolbar.getByTestId('highlight-undo-button').click();
    await expect(toolbar.getByTestId('highlight-unsaved-count')).toHaveText('1 unsaved stroke');

    // Click Save -> modal pops up above full screen
    await toolbar.getByTestId('highlight-save-button').click();
    const modal = page.getByTestId('inspection-highlight-save-modal');
    await expect(modal).toBeVisible();

    // Empty submit shows required field errors and does not POST
    await modal.getByTestId('inspection-save-confirm-button').click();
    await expect(modal.getByTestId('inspection-run-identity')).toBeVisible();
    await expect(modal.getByTestId('inspection-result-error')).toBeVisible();
    await expect(modal.getByTestId('inspection-notes-error')).toBeVisible();
    expect(state.createdPayloads).toHaveLength(0);

    // Fill out required fields and save against the selected inspection
    await modal.getByTestId('inspection-result-pass').click();
    await modal.getByTestId('inspection-notes-input').fill('Verified full-screen line trace.');
    await modal.getByTestId('inspection-save-confirm-button').click();

    await expect(modal).not.toBeVisible({ timeout: 5000 });
    expect(state.createdPayloads).toHaveLength(1);
    expect(state.createdPayloads[0]).toMatchObject({
      page: 1,
      kind: 'polyline',
      status: 'Passed',
      color: '#F97316',
      inspection_type: INSPECTION_TYPE,
      inspection_run_id: RUN_ID,
      is_inspection_highlight: true,
    });

    // Persisted highlight renders on the sheet
    const savedStroke = frame.getByTestId('saved-highlight-1');
    await expect(savedStroke).toBeAttached();
    await expect(savedStroke).toHaveAttribute('stroke', '#F97316');

    // Tapping the highlighted area pops up the info banner in full screen
    await page.mouse.click(box.x + box.width * 0.5, topY);
    const banner = frame.getByTestId('inspection-highlight-banner');
    await expect(banner).toBeVisible();
    await expect(banner.getByTestId('highlight-banner-inspection-number')).toHaveText('Inspection #15');
    await expect(banner.getByTestId('highlight-banner-status')).toHaveText('Passed');
    await expect(banner.getByTestId('highlight-banner-notes')).toHaveText('Verified full-screen line trace.');

    // Close banner
    await banner.getByTestId('highlight-info-banner-close').click();
    await expect(banner).not.toBeVisible();

    // Reload page and confirm persistence
    await page.reload();
    await expect(page.getByTestId('saved-highlight-1')).toBeAttached({ timeout: 10000 });
    await expect(page.getByTestId('saved-highlight-1')).toHaveAttribute('stroke', '#F97316');

    // Re-enter full screen and partially erase the middle of the persisted highlight
    await page.getByRole('button', { name: 'Full view' }).first().click();
    const frame2 = page.getByTestId('pan-zoom-frame');
    await expect(frame2).toHaveAttribute('data-fullscreen', 'true');
    await frame2.getByTestId('highlight-erase-button').click();

    const layer2 = frame2.getByTestId('touch-highlight-layer');
    const box2 = await layer2.boundingBox();
    expect(box2).not.toBeNull();
    if (!box2) return;

    await page.mouse.move(box2.x + box2.width * 0.5, box2.y + box2.height * 0.25);
    await page.mouse.down();
    await page.mouse.up();

    // Erasing the middle updates piece 1 (PATCH) and creates piece 2 (POST), keeping both untouched ends
    await expect(frame2.getByTestId('saved-highlight-1')).toBeAttached();
    await expect(frame2.getByTestId('saved-highlight-2')).toBeAttached();
    expect(state.patchedPayloads).toHaveLength(1);
    expect(state.patchedPayloads[0].id).toBe(1);
    expect(state.deletedIds).toEqual([]);
  });
});
