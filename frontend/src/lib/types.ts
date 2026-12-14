import type { DEVICE_ICON_IDS } from "./deviceConstants";

export type DeviceIconId = (typeof DEVICE_ICON_IDS)[number];

export interface Session {
  user: {
    id: string;
    name: string;
    email: string;
    first_name: string;
    last_name: string;
  };
  household: { id: string; name: string; member_count: number };
  csrf_token: string;
}

export interface Invitation {
  url: string;
  expires_at: string;
}

export interface InvitationPreview {
  household_name: string;
  expires_at: string;
}

export interface Registration {
  first_name: string;
  last_name: string;
  email: string;
  password: string;
  invitation_token?: string;
}

export interface Manual {
  id: string;
  filename: string;
  file_size: number;
  page_count: number | null;
  processing_status:
    "uploading" | "awaiting_processing" | "processing" | "ready" | "failed";
  processing_error: string | null;
  created_at: string;
}

export interface DeviceFields {
  icon?: DeviceIconId | null;
  name: string;
  category: string;
  manufacturer: string;
  model_number: string | null;
  notes: string | null;
}

export interface Device extends DeviceFields {
  id: string;
  ownership: "household" | "personal";
  manual: Manual | null;
  replacement: Manual | null;
  upload: Manual | null;
}

export interface UploadPolicy {
  max_bytes: number;
  max_pages: number;
}

export interface UploadTicket {
  document_id: string;
  upload_url: string;
  headers: Record<string, string>;
}

export interface ConversationSummary {
  id: string;
  title: string;
  device_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface Citation {
  label: string;
  chunk_id: string;
  document_id: string;
  device_id: string;
  device_name: string;
  filename: string;
  page_number: number;
  section?: string | null;
  available: boolean;
}

export interface ChatMessage {
  id: string;
  turn_id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
}

export interface Conversation extends ConversationSummary {
  messages: ChatMessage[];
}

export type ChatEvent =
  | { type: "status"; text: string }
  | { type: "delta"; text: string }
  | { type: "complete"; conversation: Conversation }
  | { type: "error"; message: string; status?: number };
