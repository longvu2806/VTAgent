// Deleted conversations, kept for a while: restore one, delete one for good, or empty the trash.
import { ArchiveRestoreIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useEmptyTrash, usePurgeConversation, useRestoreConversation, useTrash } from "@/api/client";
import type { TrashedConversation } from "@/api/types";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/labels";

const DAY_MS = 24 * 60 * 60 * 1000;

/** "Tự xóa sau 12 ngày", counted from now to when the server deletes it for good. */
export function purgeText(purgeAt: string, now = Date.now()): string {
  const days = Math.ceil((new Date(purgeAt).getTime() - now) / DAY_MS);
  return days <= 1 ? "Tự xóa trong hôm nay" : `Tự xóa sau ${days} ngày`;
}

export function TrashPage() {
  const { data: trash, isLoading } = useTrash();
  const restore = useRestoreConversation();
  const purge = usePurgeConversation();
  const empty = useEmptyTrash();
  const [purging, setPurging] = useState<TrashedConversation | "all" | null>(null);

  const confirmPurge = () => {
    const after = (message: string) => ({
      onSuccess: () => {
        setPurging(null);
        toast.success(message);
      },
      onError: () => toast.error("Không xóa được. Thử lại."),
    });
    if (purging === "all") empty.mutate(undefined, after("Đã dọn sạch thùng rác"));
    else if (purging) purge.mutate(purging.id, after("Đã xóa vĩnh viễn"));
  };

  return (
    <ScrollArea className="h-full">
      <div className="mx-auto flex max-w-3xl flex-col gap-6 px-8 py-8">
        <header className="flex flex-wrap items-end gap-4">
          <div className="flex flex-1 flex-col gap-1">
            <h1 className="text-2xl font-semibold tracking-tight text-ink">Thùng rác</h1>
            <p className="text-muted-foreground">
              Hội thoại đã xóa được giữ 30 ngày rồi tự xóa vĩnh viễn. Hội thoại không dùng đến trong 30 ngày (trừ hội
              thoại đã ghim) cũng tự chuyển vào đây.
            </p>
          </div>
          {trash && trash.length > 0 && (
            <Button variant="outline" onClick={() => setPurging("all")}>
              <Trash2Icon /> Dọn sạch thùng rác
            </Button>
          )}
        </header>

        {isLoading && <Skeleton className="h-24" />}
        {trash?.length === 0 && <p className="text-muted-foreground">Thùng rác trống.</p>}
        <ul className="flex flex-col divide-y rounded-lg border bg-card">
          {trash?.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="line-clamp-1 font-medium">{c.title}</span>
                <span className="text-sm text-muted-foreground">
                  Xóa ngày {formatDate(c.deleted_at)} · {purgeText(c.purge_at)}
                </span>
              </div>
              <Button
                variant="outline"
                size="sm"
                disabled={restore.isPending}
                onClick={() =>
                  restore.mutate(c.id, {
                    onSuccess: () => toast.success("Đã khôi phục hội thoại"),
                    onError: () => toast.error("Không khôi phục được. Thử lại."),
                  })
                }
              >
                <ArchiveRestoreIcon /> Khôi phục
              </Button>
              <Button variant="ghost" size="sm" className="text-destructive" onClick={() => setPurging(c)}>
                <Trash2Icon /> Xóa vĩnh viễn
              </Button>
            </li>
          ))}
        </ul>
      </div>

      <AlertDialog open={purging !== null} onOpenChange={(open) => !open && setPurging(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{purging === "all" ? "Dọn sạch thùng rác?" : "Xóa vĩnh viễn hội thoại?"}</AlertDialogTitle>
            <AlertDialogDescription>
              {purging === "all"
                ? `${trash?.length ?? 0} hội thoại trong thùng rác sẽ bị xóa vĩnh viễn. Không thể khôi phục.`
                : `“${purging?.title ?? ""}” và mọi câu trả lời trong đó sẽ bị xóa vĩnh viễn. Không thể khôi phục.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Hủy</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={purge.isPending || empty.isPending} onClick={confirmPurge}>
              Xóa vĩnh viễn
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </ScrollArea>
  );
}
