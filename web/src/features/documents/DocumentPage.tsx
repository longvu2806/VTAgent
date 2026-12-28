// One document: its version history (the current one is searched, older files are kept), a new version, deletion.
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { DownloadIcon, FileUpIcon, Trash2Icon } from "lucide-react";
import { useRef, useState } from "react";
import { useDocument, versionFileUrl } from "@/api/client";
import type { DocumentDetail } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { formatSize, formatTime, VERSION_STATUS } from "@/lib/labels";
import { DeleteDocumentDialog, useIsAdmin } from "./actions";
import { UploadChip } from "./UploadChip";
import { ACCEPTED, uploadVersion, useUploads } from "./uploads";

export function DocumentPage() {
  const { documentId } = useParams({ strict: false }) as { documentId: string };  // see ChatView
  const { data: document, isLoading, isError } = useDocument(documentId);

  return (
    <ScrollArea className="h-full">
      <div className="mx-auto flex max-w-4xl flex-col gap-6 px-8 py-8">
        <nav aria-label="Vị trí" className="text-sm text-muted-foreground">
          <Link to="/documents" className="hover:text-foreground">
            Tài liệu
          </Link>
          <span className="mx-1.5">/</span>
          <span className="text-foreground">{document?.name ?? "…"}</span>
        </nav>
        {isLoading && <Skeleton className="h-24 w-full" />}
        {isError && <p className="text-muted-foreground">Không tìm thấy tài liệu này. Có thể nó đã bị xóa.</p>}
        {document && <Detail document={document} />}
      </div>
    </ScrollArea>
  );
}

function Detail({ document: d }: { document: DocumentDetail }) {
  const navigate = useNavigate();
  const admin = useIsAdmin();
  const uploads = useUploads((s) => s.items);
  const [deleting, setDeleting] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  return (
    <>
      <header className="flex flex-col gap-1.5">
        <h1 className="text-2xl font-semibold tracking-tight text-balance text-ink">{d.name}</h1>
        <p className="text-muted-foreground">
          {d.versions} phiên bản. Chỉ phiên bản hiện hành được dùng để trả lời; các tệp cũ vẫn được giữ lại.
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <input
            ref={picker}
            type="file"
            hidden
            accept={ACCEPTED}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) uploadVersion(d.id, file);
              e.target.value = "";
            }}
          />
          <Button variant="outline" onClick={() => picker.current?.click()}>
            <FileUpIcon /> Tải phiên bản mới
          </Button>
          {admin && (
            <Button variant="ghost" size="icon" aria-label="Xóa tài liệu" onClick={() => setDeleting(true)}>
              <Trash2Icon />
            </Button>
          )}
        </div>
      </header>
      {uploads.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {uploads.map((u) => (
            <UploadChip key={u.jobId} upload={u} />
          ))}
        </div>
      )}
      <section className="flex flex-col gap-2">
        <h2 className="font-semibold">Lịch sử phiên bản</h2>
        <ol className="flex flex-col divide-y rounded-lg border">
          {[...d.history].reverse().map((v) => (
            <li key={v.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
              <span className="font-medium tabular-nums">Phiên bản {v.seq}</span>
              <Badge variant={v.status === "ready" ? "default" : v.status === "failed" ? "destructive" : "secondary"}>
                {VERSION_STATUS[v.status]}
              </Badge>
              <span className="text-muted-foreground">{v.file_name}</span>
              <span className="text-sm text-muted-foreground tabular-nums">
                {formatSize(v.size_bytes)}
                {v.n_chunks !== null && ` · ${v.n_chunks} đoạn`}
              </span>
              <span className="ml-auto text-sm text-muted-foreground tabular-nums">{formatTime(v.created_at)}</span>
              <a
                href={versionFileUrl(v.id)}
                download={v.file_name}
                aria-label={`Tải tệp gốc của phiên bản ${v.seq}`}
                className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
              >
                <DownloadIcon />
              </a>
              {v.error && <p className="w-full text-sm text-destructive">{v.error}</p>}
            </li>
          ))}
        </ol>
      </section>
      <DeleteDocumentDialog
        document={deleting ? d : null}
        onClose={() => setDeleting(false)}
        onDeleted={() => navigate({ to: "/documents" })}
      />
    </>
  );
}
