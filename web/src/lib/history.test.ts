import { describe, expect, it } from "vitest";
import type { TurnOut } from "@/api/types";
import { turnsToMessages } from "./history";

const turn = (over: Partial<TurnOut>): TurnOut => ({
  id: "t1", seq: 1, question: "Hỏi?", answer: "Câu một [S1].", status: "answered", outcome: "pass", latency_ms: 1000,
  created_at: "2026-12-21T00:00:00Z", citations: [], ...over,
});

describe("turnsToMessages", () => {
  it("pairs each question with its answer", () => {
    const messages = turnsToMessages([turn({}), turn({ id: "t2" })]);
    expect(messages.map((m) => m.role)).toEqual(["user", "assistant", "user", "assistant"]);
  });

  it("keeps what the critic decided and how long the answer took", () => {
    const [, answer] = turnsToMessages([turn({ outcome: "decompose", latency_ms: 4200 })]);
    expect(answer.parts.find((p) => p.type === "data-turn")).toEqual({
      type: "data-turn",
      data: { id: "t1", status: "answered", outcome: "decompose", latency_ms: 4200 },
    });
  });
});
