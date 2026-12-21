// Rebuild chat messages from stored turns, so a reopened conversation shows its answers with the same citation
// chips as when they streamed.
import type { VTMessage } from "@/api/stream";
import type { TurnOut } from "@/api/types";

export function turnsToMessages(turns: TurnOut[]): VTMessage[] {
  return turns.flatMap((t): VTMessage[] => [
    { id: `q-${t.id}`, role: "user", parts: [{ type: "text", text: t.question }] },
    {
      id: t.id,
      role: "assistant",
      parts: [
        { type: "text", text: t.answer, state: "done" },
        { type: "data-citations", data: t.citations },
        { type: "data-turn", data: { id: t.id, status: t.status, outcome: t.outcome, latency_ms: t.latency_ms } },
      ],
    },
  ]);
}
