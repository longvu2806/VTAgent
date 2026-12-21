// The user's conversations in the sidebar, most recent first, each with a menu to delete it.
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { EllipsisIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useConversations, useDeleteConversation } from "@/api/client";
import type { ConversationOut } from "@/api/types";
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
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { forgetChat } from "@/features/chat/chats";
import { useUi } from "@/stores/ui";

export function ConversationList() {
  const { data: conversations = [] } = useConversations();
  return (
    <section className="flex flex-col gap-0.5" aria-label="Gần đây">
      <h2 className="px-2.5 pb-1 text-xs font-medium text-muted-foreground">Gần đây</h2>
      {conversations.length === 0 && <p className="px-2.5 text-sm text-muted-foreground">Chưa có hội thoại nào.</p>}
      <ul className="flex flex-col gap-0.5">
        {conversations.map((c) => (
          <ConversationItem key={c.id} conversation={c} />
        ))}
      </ul>
    </section>
  );
}

function ConversationItem({ conversation: c }: { conversation: ConversationOut }) {
  const [confirming, setConfirming] = useState(false);
  const remove = useDeleteConversation();
  const navigate = useNavigate();
  const { conversationId } = useParams({ strict: false });

  const deleteConversation = () =>
    remove.mutate(c.id, {
      onSuccess: () => {
        setConfirming(false);
        forgetChat(c.id);
        if (conversationId === c.id) {
          useUi.getState().closeSource();
          navigate({ to: "/" });
        }
        toast.success("Đã xóa hội thoại");
      },
      onError: () => toast.error("Không xóa được hội thoại. Thử lại."),
    });

  return (
    <li className="group/item relative">
      <Link
        to="/c/$conversationId"
        params={{ conversationId: c.id }}
        className="block rounded-md py-2 pr-9 pl-2.5 text-sm hover:bg-sidebar-accent data-[status=active]:bg-sidebar-accent data-[status=active]:font-medium"
      >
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
          <DropdownMenuItem variant="destructive" onClick={() => setConfirming(true)}>
            <Trash2Icon /> Xóa
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Xóa hội thoại?</AlertDialogTitle>
            <AlertDialogDescription>
              “{c.title}” và mọi câu trả lời trong đó sẽ bị xóa. Không thể hoàn tác.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Hủy</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={remove.isPending} onClick={deleteConversation}>
              Xóa hội thoại
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </li>
  );
}
