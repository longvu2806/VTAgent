// One answer: a live line naming the agent's current stage while it runs, then the answer with its citations and
// what the critic did with the draft.
import { CheckIcon, CopyIcon, InfoIcon, SearchXIcon, SparklesIcon } from "lucide-react";
import { useState } from "react";
import type { TurnData, VTMessage } from "@/api/stream";
import { Button } from "@/components/ui/button";
import { outcomeText, stageText } from "@/lib/labels";
import { FinalAnswer } from "./FinalAnswer";

function partsOf(message: VTMessage) {
  let stage, citations, turn;
  let answer = "";
  for (const p of message.parts) {
    if (p.type === "data-stage") stage = p.data;
    else if (p.type === "data-citations") citations = p.data;
    else if (p.type === "data-turn") turn = p.data;
    else if (p.type === "text") answer += p.text;
  }
  return { stage, citations: citations ?? [], turn, answer };
}

interface Props {
  message: VTMessage;
  running: boolean;
  /** The turn failed and the thread shows the error with a retry below it. */
  failed: boolean;
}

export function AssistantMessage({ message, running, failed }: Props) {
  const { stage, citations, turn, answer } = partsOf(message);
  const done = answer.length > 0;

  return (
    <article className="flex flex-col gap-3">
      {!done && !failed && (
        <p className="flex items-center gap-2.5 text-sm text-muted-foreground" aria-live="polite">
          {running && <span className="size-1.5 animate-pulse rounded-full bg-ink" aria-hidden />}
          {running ? (stage ? stageText(stage.node) : "Đang gửi câu hỏi") : "Đã dừng trước khi có câu trả lời."}
        </p>
      )}
      {done && turn?.status === "not_found" && <NotFound text={answer} />}
      {done && turn?.status !== "not_found" && (
        <div className="flex animate-in flex-col gap-3 duration-300 fade-in-0">
          <FinalAnswer text={answer} citations={citations} />
          <AnswerFooter answer={answer} turn={turn} />
        </div>
      )}
    </article>
  );
}

/** The fixed refusal: nothing in the organisation's documents answers the question. */
function NotFound({ text }: { text: string }) {
  const [first, ...rest] = text.split("\n");
  return (
    <div className="flex animate-in items-start gap-3 rounded-lg bg-muted px-4 py-3 duration-300 fade-in-0">
      <SearchXIcon className="mt-0.5 size-4.5 shrink-0 text-muted-foreground" />
      <div className="flex flex-col gap-0.5">
        <p>{first}</p>
        {rest.join(" ").trim() && <p className="text-sm text-muted-foreground">{rest.join(" ").trim()}</p>}
        <p className="text-sm text-muted-foreground">Thử hỏi theo cách khác, hoặc nạp tài liệu có nội dung này.</p>
      </div>
    </div>
  );
}

function AnswerFooter({ answer, turn }: { answer: string; turn: TurnData | undefined }) {
  const [copied, setCopied] = useState(false);
  const outcome = turn?.outcome ?? null;
  return (
    <div className="flex items-center gap-1 text-sm text-muted-foreground">
      <span className="flex items-center gap-1.5">
        {outcome === null ? <InfoIcon className="size-4" /> : <SparklesIcon className="size-4 text-ink" />}
        {outcomeText(outcome)}
        {turn && <span className="tabular-nums"> · {(turn.latency_ms / 1000).toFixed(0)} giây</span>}
      </span>
      <Button
        variant="ghost"
        size="icon-sm"
        className="ml-auto"
        aria-label="Sao chép câu trả lời"
        onClick={() => {
          navigator.clipboard.writeText(answer.replace(/\[S\d+(?:\s*,\s*S\d+)*\]/g, "").trim());
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        }}
      >
        {copied ? <CheckIcon /> : <CopyIcon />}
      </Button>
    </div>
  );
}
