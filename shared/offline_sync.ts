/**
 * Offline field sync contracts.
 * Decisions: Notes/architectural-impact/offline-field-sync-decisions.md
 */

export type DeviceStatus = "active" | "revoked" | "lost";

export type MarkupEventKind = "create" | "amend" | "void";

export type MarkupApplyStatus = "applied" | "stale_revision" | "rejected";

export type SyncConflictKind =
  | "stale_revision"
  | "unknown_target"
  | "auth_expired"
  | "device_revoked"
  | "validation_failed"
  | "divergent_duplicate";

export type SyncConflictStatus = "open" | "resolved" | "dismissed";

export type SyncConflictResolution =
  | "reapplied_to_new_revision"
  | "discarded"
  | "manually_merged";

/** Client → server event (append-only; never mutate prior events). */
export type InspectionMarkupEventInput = {
  clientEventId: string;
  deviceKey: string;
  projectId: number;
  drawingId: number;
  /** Snapshot at download; mismatch → conflict, no geometry remap. */
  drawingRevisionToken: string;
  page: number;
  /** Drawing-page type-layer scope for highlight events. */
  inspectionLayerId?: number | null;
  /** Optional evidence-run provenance. */
  inspectionRunId?: number | null;
  eventKind: MarkupEventKind;
  /** Stable logical markup id across create/amend/void. */
  markupEntityId: string;
  /** Root create event id; null for create, required for amend/void. */
  targetEventId?: number | null;
  payloadSchemaVersion?: number;
  /** Required for create/amend; must be null for void. */
  payload?: {
    kind?: string;
    points?: number[][];
    label?: string | null;
    inspectionType?: string | null;
    status?: string | null;
    color?: string | null;
  } | null;
  /** Client event timestamp (ISO). */
  createdAt: string;
};

export type RegisteredDeviceInput = {
  deviceKey: string;
  platform: "ios" | "android" | "web" | string;
  osVersion?: string | null;
  appVersion?: string | null;
  deviceModel?: string | null;
  label?: string | null;
};

/**
 * Offline queue rules (client):
 * - Persist events independently of access-token lifetime.
 * - Refresh auth before flush; on 401 keep queue and re-auth — never drop events.
 * - Target offline window ≥ 14 days unless IdP policy forces shorter.
 * - Pull with overlap (seq > last_seen - 100) and dedupe by id.
 */
export const OFFLINE_QUEUE_POLICY = {
  minOfflinePromiseDays: 14,
  dropQueueOnAuthFailure: false,
  silentRemapOnRevisionMismatch: false,
  pullSeqOverlap: 100,
} as const;
