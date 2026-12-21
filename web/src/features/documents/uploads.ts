// Uploading documents: one request per file, then the ingest job is followed until the worker has indexed it.
import { toast } from "sonner";
import { create } from "zustand";
import { api, ApiError, getJob } from "@/api/client";
import type { Uploaded } from "@/api/types";
import { queryClient } from "@/lib/query";

export interface Upload {
  jobId: string;
  fileName: string;
  status: "uploading" | "queued" | "running";
  error: string | null;
}

interface UploadState {
  items: Upload[];
  put: (upload: Upload) => void;
  patch: (jobId: string, change: Partial<Upload>) => void;
  remove: (jobId: string) => void;
}

export const useUploads = create<UploadState>((set) => ({
  items: [],
  put: (upload) => set((s) => ({ items: [...s.items, upload] })),
  patch: (jobId, change) => set((s) => ({ items: s.items.map((u) => (u.jobId === jobId ? { ...u, ...change } : u)) })),
  remove: (jobId) => set((s) => ({ items: s.items.filter((u) => u.jobId !== jobId) })),
}));

export const ACCEPTED = ".pdf,.docx";
const POLL_MS = 2000;

/** Polls the job until the worker is done with it. */
async function follow(jobId: string, fileName: string, newVersion: boolean) {
  const { patch, remove } = useUploads.getState();
  for (;;) {
    await new Promise((r) => setTimeout(r, POLL_MS));
    let job;
    try {
      job = await getJob(jobId);
    } catch {
      continue; // a network hiccup: ask again
    }
    queryClient.invalidateQueries({ queryKey: ["documents"] });
    if (job.status === "done") {
      remove(jobId);
      toast.success(newVersion ? `Đã nạp phiên bản mới từ ${fileName}` : `Đã nạp ${fileName}`);
      return;
    }
    if (job.status === "failed") return patch(jobId, { error: job.error ?? "Không nạp được tệp này." });
    patch(jobId, { status: job.status });
  }
}

async function send(file: File, documentId?: string) {
  const { put, patch } = useUploads.getState();
  const temp = `upload-${crypto.randomUUID()}`;
  put({ jobId: temp, fileName: file.name, status: "uploading", error: null });
  const form = new FormData();
  form.append("file", file);
  if (documentId) form.append("document_id", documentId);
  try {
    const uploaded = await api<Uploaded>("/documents", { method: "POST", body: form });
    useUploads.setState((s) => ({
      items: s.items.map((u) => (u.jobId === temp ? { ...u, jobId: uploaded.job_id, status: "queued" } : u)),
    }));
    queryClient.invalidateQueries({ queryKey: ["documents"] });
    follow(uploaded.job_id, file.name, documentId !== undefined);
  } catch (e) {
    patch(temp, { error: e instanceof ApiError ? e.message : "Không tải được tệp lên." });
  }
}

export async function uploadFiles(files: File[]) {
  for (const file of files) await send(file);
}

/** A new version of a document: the previous one stays in its history. */
export const uploadVersion = (documentId: string, file: File) => send(file, documentId);
