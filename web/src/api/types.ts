// REST payloads of the VTAgent API (api/schemas.py). Keep in step with it.

export type Role = "admin" | "member";

export interface TenantOut {
  id: string;
  name: string;
  role: Role;
}

export interface Me {
  email: string;
  name: string;
  tenant_id: string;
  role: Role;
  tenants: TenantOut[];
}

export interface MemberOut {
  email: string;
  name: string;
  role: Role;
  active: boolean;
  google: boolean; // has signed in with Google
  password: boolean; // can sign in with a password
}

export type VersionStatus = "queued" | "indexing" | "ready" | "failed" | "superseded";

export interface VersionOut {
  id: string;
  seq: number;
  file_name: string;
  size_bytes: number;
  status: VersionStatus;
  n_chunks: number | null;
  error: string | null;
  created_at: string;
  indexed_at: string | null;
}

export interface DocumentOut {
  id: string;
  name: string;
  current_version_id: string | null;
  versions: number;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail extends DocumentOut {
  history: VersionOut[];
}

export interface Uploaded {
  document_id: string;
  version_id: string;
  seq: number;
  job_id: string;
}

export interface JobOut {
  id: string;
  version_id: string;
  status: "queued" | "running" | "done" | "failed";
  attempts: number;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface CitationOut {
  label: string; // "S1"
  chunk_id: string;
  document_id: string;
  document_title: string;
  version_id: string;
  source: string; // the file name
  section: string; // "Chương II › Điều 5 › Khoản 2"
  page: number | null;
  text: string;
}

export interface PassageOut {
  chunk_id: string;
  document_id: string;
  document_title: string;
  version_id: string;
  source: string;
  section: string;
  page: number | null;
  text: string; // the cited passage
  context: string; // the section it belongs to
}

export type TurnStatus = "answered" | "not_found";

export interface TurnOut {
  id: string;
  seq: number;
  question: string;
  answer: string;
  status: TurnStatus;
  outcome: string | null; // what the critic decided: pass, precision, decompose (", rewrite cut off")
  latency_ms: number;
  created_at: string;
  citations: CitationOut[];
}

export interface ConversationOut {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  pinned: boolean;
}

/** One page of the conversation list: pinned first, then the most recently used. */
export interface ConversationPage {
  items: ConversationOut[];
  page: number;
  pages: number;
  total: number;
}

export interface TrashedConversation extends ConversationOut {
  deleted_at: string;
  purge_at: string;
}

export interface ConversationDetail extends ConversationOut {
  turns: TurnOut[];
}
