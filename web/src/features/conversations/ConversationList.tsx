// The user's conversations in the sidebar, ten a page, pinned ones first. Each has a menu to pin, rename or delete
// it; a deleted one goes to the trash, which is linked below the list.
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ChevronLeftIcon, ChevronRightIcon, EllipsisIcon, PencilIcon, PinIcon, PinOffIcon, Trash2Icon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import {
  useConversations,
  useDeleteConversation,
  useRestoreConversation,
  useTrash,
  useUpdateConversation,
} from "@/api/client";
import type { ConversationOut } from "@/api/types";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { forgetChat } from "@/features/chat/chats";
import { useUi } from "@/stores/ui";

const MAX_PAGE_BUTTONS = 7; // more pages than this: arrows and "page n / m" instead of a button each

export function ConversationList() {
  const [page, setPage] = useState(1);
  const { data } = useConversations(page);
  const { data: trash = [] } = useTrash();
  const pages = data?.pages ?? 1;

  useEffect(() => {
    if (page > pages) setPage(pages); // the last page emptied by a delete
  }, [page, pages]);

  return (
    <section className="flex flex-col gap-0.5" aria-label="Gần đây">
      <h2 className="px-2.5 pb-1 text-xs font-medium text-muted-foreground">Gần đây</h2>
      {data?.total === 0 && <p className="px-2.5 text-sm text-muted-foreground">Chưa có hội thoại nào.</p>}
      <ul className="flex flex-col gap-0.5">
        {data?.items.map((c) => (
          <ConversationItem key={c.id} conversation={c} />
        ))}
      </ul>
      {pages > 1 && <Pager page={page} pages={pages} onPage={setPage} />}
      <Link
        to="/trash"
        className="mt-2 flex items-center gap-2 rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:bg-sidebar-accent data-[status=active]:bg-sidebar-accent data-[status=active]:text-foreground"
      >
        <Trash2Icon className="size-4" />
        <span className="flex-1">Thùng rác</span>
        {trash.length > 0 && <span className="text-xs tabular-nums">{trash.length}</span>}
      </Link>
    </section>
  );
}

function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  return (
    <nav aria-label="Các trang hội thoại" className="flex flex-wrap items-center gap-0.5 px-1.5 pt-1">
      {pages <= MAX_PAGE_BUTTONS ? (
        Array.from({ length: pages }, (_, i) => i + 1).map((n) => (
          <Button
            key={n}
            variant={n === page ? "secondary" : "ghost"}
            size="icon-sm"
            aria-label={`Trang ${n}`}
            aria-current={n === page ? "page" : undefined}
            onClick={() => onPage(n)}
          >
            {n}
          </Button>
        ))
      ) : (
        <>
          <Button variant="ghost" size="icon-sm" aria-label="Trang trước" disabled={page === 1} onClick={() => onPage(page - 1)}>
            <ChevronLeftIcon />
          </Button>
          <span className="px-1 text-xs tabular-nums text-muted-foreground">
            Trang {page} / {pages}
          </span>
          <Button variant="ghost" size="icon-sm" aria-label="Trang sau" disabled={page === pages} onClick={() => onPage(page + 1)}>
            <ChevronRightIcon />
          </Button>
        </>
      )}
    </nav>
  );
}

function ConversationItem({ conversation: c }: { conversation: ConversationOut }) {
  const [renaming, setRenaming] = useState(false);
  const update = useUpdateConversation();
  const remove = useDeleteConversation();
  const restore = useRestoreConversation();
  const navigate = useNavigate();
  const { conversationId } = useParams({ strict: false });

  const pin = () =>
    update.mutate(
      { id: c.id, pinned: !c.pinned },
      { onError: () => toast.error(c.pinned ? "Không bỏ ghim được. Thử lại." : "Không ghim được. Thử lại.") },
    );

  const moveToTrash = () =>
    remove.mutate(c.id, {
      onSuccess: () => {
        forgetChat(c.id);
        if (conversationId === c.id) {
          useUi.getState().closeSource();
          navigate({ to: "/" });
        }
        toast.success("Đã chuyển hội thoại vào thùng rác", {
          action: { label: "Hoàn tác", onClick: () => restore.mutate(c.id) },
          duration: 10_000, // time to reach the button
        });
      },
      onError: () => toast.error("Không xóa được hội thoại. Thử lại."),
    });

  if (renaming) {
    return (
      <li>
        <RenameInput
          title={c.title}
          onDone={(title) => {
            setRenaming(false);
            if (title && title !== c.title)
              update.mutate({ id: c.id, title }, { onError: () => toast.error("Không đổi tên được. Thử lại.") });
          }}
        />
      </li>
    );
  }

  return (
    <li className="group/item relative">
      <Link
        to="/c/$conversationId"
        params={{ conversationId: c.id }}
        className="flex items-center gap-1.5 rounded-md py-2 pr-9 pl-2.5 text-sm hover:bg-sidebar-accent data-[status=active]:bg-sidebar-accent data-[status=active]:font-medium"
      >
        {c.pinned && <PinIcon aria-label="Đã ghim" className="size-3.5 shrink-0 text-muted-foreground" />}
        <span className="line-clamp-1">{c.title}</span>
      </Link>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Tùy chọn cho hội thoại ${c.title}`}
              className="absolute top-1/2 right-1 -translate-y-1/2 opacity-0 group-hover/item:opacity-100 focus-visible:opacity-100 data-[popup-open]:opacity-100"
            />
          }
        >
          <EllipsisIcon />
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-44">
          <DropdownMenuItem onClick={pin}>
            {c.pinned ? (
              <>
                <PinOffIcon /> Bỏ ghim
              </>
            ) : (
              <>
                <PinIcon /> Ghim
              </>
            )}
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => setRenaming(true)}>
            <PencilIcon /> Đổi tên
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onClick={moveToTrash}>
            <Trash2Icon /> Xóa
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  );
}

/** Enter or leaving the field saves; Escape cancels. */
function RenameInput({ title, onDone }: { title: string; onDone: (title: string | null) => void }) {
  const [value, setValue] = useState(title);
  const done = useRef(false); // Escape, then the blur of the field going away, must not save
  const finish = (result: string | null) => {
    if (done.current) return;
    done.current = true;
    onDone(result);
  };
  return (
    <Input
      autoFocus
      aria-label="Tên mới của hội thoại"
      value={value}
      maxLength={200}
      onFocus={(e) => e.currentTarget.select()}
      onChange={(e) => setValue(e.target.value)}
      onBlur={() => finish(value.trim() || null)}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") finish(null);
      }}
      className="h-9 text-sm"
    />
  );
}
