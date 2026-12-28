import { DefaultChatTransport } from "ai";
import { API } from "@/api/client";
import type { VTMessage } from "@/api/stream";

/** Sends only the new question; the server keeps the conversation. */
export function chatTransport(conversationId: string) {
  return new DefaultChatTransport<VTMessage>({
    api: `${API}/conversations/${conversationId}/turns`,
    credentials: "same-origin",
    prepareSendMessagesRequest: ({ messages }) => {
      const last = messages[messages.length - 1];
      const question = last.parts.map((p) => (p.type === "text" ? p.text : "")).join("");
      return { body: { question } };
    },
  });
}
