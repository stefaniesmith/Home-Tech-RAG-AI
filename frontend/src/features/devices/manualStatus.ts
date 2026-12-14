import type { Manual } from "../../lib/types";

export const MANUAL_STATUS_LABELS = {
  uploading: "Upload not complete",
  awaiting_processing: "Awaiting processing",
  processing: "Processing manual",
  ready: "Ready",
  failed: "Processing failed",
} satisfies Record<Manual["processing_status"], string>;
