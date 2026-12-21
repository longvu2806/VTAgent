import { FileTextIcon, LoaderIcon, TriangleAlertIcon, XIcon } from "lucide-react";
import { type Upload, useUploads } from "./uploads";

const STATUS: Record<Upload["status"], string> = {
  uploading: "Đang tải lên",
  queued: "Đang chờ nạp",
  running: "Đang nạp",
};

/** A file being ingested, or why it was refused. */
export function UploadChip({ upload: u }: { upload: Upload }) {
  const remove = useUploads((s) => s.remove);
  if (u.error) {
    return (
      <span className="flex max-w-80 items-center gap-1.5 rounded-md border border-destructive/40 bg-destructive/5 py-1 pr-1 pl-2 text-xs text-destructive">
        <TriangleAlertIcon className="size-3.5 shrink-0" />
        <span className="truncate" title={`${u.fileName}: ${u.error}`}>
          {u.fileName}: {u.error}
        </span>
        <button type="button" aria-label={`Đóng thông báo lỗi của ${u.fileName}`} onClick={() => remove(u.jobId)}>
          <XIcon className="size-3.5" />
        </button>
      </span>
    );
  }
  return (
    <span className="flex max-w-80 items-center gap-2 rounded-md border bg-card py-1 pr-2 pl-2 text-xs" aria-live="polite">
      <FileTextIcon className="size-3.5 shrink-0 text-muted-foreground" />
      <span className="truncate">{u.fileName}</span>
      <span className="flex shrink-0 items-center gap-1 text-muted-foreground">
        <LoaderIcon className="size-3 animate-spin" />
        {STATUS[u.status]}
      </span>
    </span>
  );
}
