import { useNavigate } from "@tanstack/react-router";
import { useCreateConversation, useDocuments } from "@/api/client";
import { chatFor } from "./chats";
import { ChatFrame } from "./ChatFrame";
import { Composer } from "./Composer";

export function NewChat() {
  const navigate = useNavigate();
  const create = useCreateConversation();
  const { data: documents = [] } = useDocuments();
  const ask = (question: string) =>
    create.mutate(question.length > 60 ? `${question.slice(0, 60).trimEnd()}…` : question, {
      onSuccess: (c) => {
        chatFor(c.id).sendMessage({ text: question });
        navigate({ to: "/c/$conversationId", params: { conversationId: c.id } });
      },
    });

  return (
    <ChatFrame composer={<Composer onSend={ask} running={create.isPending} autoFocus />}>
      <div className="flex min-h-[55vh] flex-col justify-end gap-3 pb-6">
        <h1 className="text-2xl font-semibold tracking-tight text-ink">Hỏi về tài liệu của bạn</h1>
        <p className="max-w-[38rem] text-muted-foreground">
          Câu trả lời chỉ dựa trên {documents.length} tài liệu của tổ chức bạn. Mỗi ý kèm trích dẫn tới điều, khoản và
          trang; bản nháp được đối chiếu lại với nguồn trước khi hiện ra.
        </p>
      </div>
    </ChatFrame>
  );
}
