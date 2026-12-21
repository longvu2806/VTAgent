// Vietnamese wording for values that come from the API.
import type { StageNode } from "@/api/stream";
import type { Role, VersionStatus } from "@/api/types";

export const formatDate = (iso: string) => new Intl.DateTimeFormat("vi-VN", { dateStyle: "medium" }).format(new Date(iso));
export const formatTime = (iso: string) =>
  new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short" }).format(new Date(iso));

export const formatSize = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

/** What the agents are doing, named after the nodes of their graphs (core/agent/). */
const STAGE: Record<StageNode, string> = {
  coordinator_route: "Đang hiểu câu hỏi",
  search: "Đang tìm trong kho tài liệu",
  gather_evidence: "Đang tìm bằng chứng",
  sort: "Đang xác định câu trả lời nằm ở đâu",
  choose: "Đang chọn tài liệu cần đọc kỹ",
  read: "Đang đọc kỹ các tài liệu đã chọn",
  sweep: "Đang hỏi từng tài liệu trong kho",
  catalogue: "Đang lập danh mục tài liệu",
  write_draft: "Đang soạn bản nháp",
  criticise: "Đang đối chiếu bản nháp với nguồn",
  narrow: "Đang chọn lại những đoạn cần thiết",
  plan_searches: "Đang lập kế hoạch tìm thêm",
  run_plan: "Đang tìm thêm bằng chứng còn thiếu",
  rewrite_answer: "Đang soạn lại câu trả lời",
  finish: "Đang hoàn tất",
};

export const stageText = (node: StageNode) => STAGE[node] ?? "Đang xử lý";

/** What the critic did with the draft; null when the critic is off. */
export function outcomeText(outcome: string | null): string {
  if (outcome === null) return "Chưa kiểm chứng tự động";
  if (outcome.endsWith("rewrite cut off")) return "Giữ bản nháp: bản soạn lại không hoàn tất";
  if (outcome === "pass") return "Đã đối chiếu với nguồn";
  if (outcome === "precision") return "Đã soạn lại sau khi đối chiếu với nguồn";
  return "Đã tìm thêm bằng chứng và soạn lại";
}

export const VERSION_STATUS: Record<VersionStatus, string> = {
  queued: "Đang chờ nạp",
  indexing: "Đang nạp",
  ready: "Hiện hành",
  failed: "Không nạp được",
  superseded: "Phiên bản cũ",
};

export const ROLE: Record<Role, string> = { admin: "Quản trị", member: "Thành viên" };
