// REST client and TanStack Query hooks for the VTAgent API (/api/v1). The session is an HttpOnly cookie the
// browser sends by itself.
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  ConversationDetail,
  ConversationOut,
  ConversationPage,
  DocumentDetail,
  DocumentOut,
  JobOut,
  Me,
  MemberOut,
  PassageOut,
  Role,
  TrashedConversation,
} from "./types";

export const API = "/api/v1";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = init?.body instanceof FormData;
  const res = await fetch(`${API}${path}`, {
    credentials: "same-origin",
    ...init,
    headers: isForm ? init?.headers : { "content-type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    const problem = await res.json().catch(() => ({}));
    throw new ApiError(res.status, typeof problem.detail === "string" ? problem.detail : res.statusText);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

// Session
export const useMe = () =>
  useQuery({
    queryKey: ["me"],
    queryFn: () => api<Me>("/auth/me").catch((e) => (e instanceof ApiError && e.status === 401 ? null : Promise.reject(e))),
    staleTime: 60_000,
  });

export function useSignIn() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api<Me>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (me) => {
      client.clear();
      client.setQueryData(["me"], me);
    },
  });
}

export interface Providers {
  password: boolean;
  google: boolean;
  signup: boolean;
}

export const useProviders = () =>
  useQuery({ queryKey: ["providers"], queryFn: () => api<Providers>("/auth/providers"), staleTime: Infinity });

/** A new account with an organisation of its own; signed in at once. */
export function useSignUp() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; password: string; name: string; organisation: string }) =>
      api<Me>("/auth/signup", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (me) => {
      client.clear();
      client.setQueryData(["me"], me);
    },
  });
}

/** Signs in, or signs up, with Google: a full page load, since Google sends the browser back to the server. */
export const googleSignIn = (organisation = "") =>
  window.location.assign(`${API}/auth/google/start${organisation ? `?organisation=${encodeURIComponent(organisation)}` : ""}`);

export function useSignOut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/auth/logout", { method: "POST" }),
    onSuccess: () => {
      client.clear();
      client.setQueryData(["me"], null);
    },
  });
}

/** Everything shown now belongs to ``me``'s organisation. Not ``clear()``: a list still on screen keeps the data it
 *  holds and is not asked again, so the sidebar showed the old organisation's conversations. Resetting makes every
 *  query start over, and the ones on screen load again. */
export async function showOrganisation(client: QueryClient, me: Me) {
  client.setQueryData(["me"], me);
  await client.resetQueries({ predicate: (query) => query.queryKey[0] !== "me" });
}

/** Another organisation the user belongs to: everything shown changes with it. */
export function useSwitchTenant() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (tenantId: string) => api<Me>("/auth/tenant", { method: "POST", body: JSON.stringify({ tenant_id: tenantId }) }),
    onSuccess: (me) => showOrganisation(client, me),
  });
}

export const useChangePassword = () =>
  useMutation({
    mutationFn: (body: { current: string; new: string }) =>
      api<void>("/auth/password", { method: "POST", body: JSON.stringify(body) }),
  });

// Members and the organisation (administrators)
export function useRenameOrganisation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => api<Me>("/admin/organisation", { method: "PATCH", body: JSON.stringify({ name }) }),
    onSuccess: (me) => client.setQueryData(["me"], me),
  });
}

export const useMembers = () => useQuery({ queryKey: ["members"], queryFn: () => api<MemberOut[]>("/admin/members") });

export function useAddMember() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; role: Role; name: string; password: string | null }) =>
      api<void>("/admin/members", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["members"] }),
  });
}

export function useRemoveMember() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (email: string) => api<void>(`/admin/members/${encodeURIComponent(email)}`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["members"] }),
  });
}

// Documents
export const useDocuments = () => useQuery({ queryKey: ["documents"], queryFn: () => api<DocumentOut[]>("/documents") });

export const useDocument = (id: string | undefined) =>
  useQuery({
    queryKey: ["documents", id],
    queryFn: () => api<DocumentDetail>(`/documents/${id}`),
    enabled: id !== undefined,
  });

export const versionFileUrl = (versionId: string) => `${API}/versions/${versionId}/file`;

/** The original file of a version, to show cited pages as they look in the source. */
export const useVersionFile = (versionId: string | undefined) =>
  useQuery({
    queryKey: ["versions", versionId, "file"],
    queryFn: async () => {
      const res = await fetch(versionFileUrl(versionId!), { credentials: "same-origin" });
      if (!res.ok) throw new ApiError(res.status, res.statusText);
      return res.blob();
    },
    enabled: versionId !== undefined,
    staleTime: Infinity,
  });

export function useDeleteDocument() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<void>(`/documents/${id}`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["documents"] }),
  });
}

export const getJob = (id: string) => api<JobOut>(`/jobs/${id}`);

export const usePassage = (chunkId: string | undefined) =>
  useQuery({
    queryKey: ["passages", chunkId],
    queryFn: () => api<PassageOut>(`/passages/${chunkId}`),
    enabled: chunkId !== undefined,
    staleTime: Infinity,
  });

// Conversations
export const useConversations = (page: number) =>
  useQuery({
    queryKey: ["conversations", "page", page],
    queryFn: () => api<ConversationPage>(`/conversations?page=${page}`),
    placeholderData: (previous) => previous, // the old page stays while the next one loads
  });

export const useConversation = (id: string) =>
  useQuery({ queryKey: ["conversations", id], queryFn: () => api<ConversationDetail>(`/conversations/${id}`) });

export function useCreateConversation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (title: string) => api<ConversationOut>("/conversations", { method: "POST", body: JSON.stringify({ title }) }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["conversations"] }),
  });
}

/** Renames, pins or unpins. */
export function useUpdateConversation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...change }: { id: string; title?: string; pinned?: boolean }) =>
      api<ConversationOut>(`/conversations/${id}`, { method: "PATCH", body: JSON.stringify(change) }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["conversations"] }),
  });
}

/** Moves a conversation to the trash. */
export function useDeleteConversation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<void>(`/conversations/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["conversations"] });
      client.invalidateQueries({ queryKey: ["trash"] });
    },
  });
}

// The trash: deleted conversations, kept until restored or deleted for good
export const useTrash = () =>
  useQuery({ queryKey: ["trash"], queryFn: () => api<TrashedConversation[]>("/trash/conversations") });

function useTrashMutation<T>(request: (arg: T) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: request,
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["trash"] });
      client.invalidateQueries({ queryKey: ["conversations"] });
    },
  });
}

export const useRestoreConversation = () =>
  useTrashMutation((id: string) => api<ConversationOut>(`/trash/conversations/${id}/restore`, { method: "POST" }));

export const usePurgeConversation = () =>
  useTrashMutation((id: string) => api<void>(`/trash/conversations/${id}`, { method: "DELETE" }));

export const useEmptyTrash = () => useTrashMutation(() => api<void>("/trash/conversations", { method: "DELETE" }));
