// The answer stream (api/stream.py): AI SDK UI Message Stream v1 with VTAgent data parts. The stages of the
// agents arrive as they start; the answer arrives once, whole, with its citations and the turn.
import type { UIMessage, UIMessageChunk } from "ai";
import type { CitationOut, TurnStatus } from "./types";

/** A node of an agent graph, as named in core/agent/. */
export type StageNode =
  | "coordinator_route"
  | "search"
  | "gather_evidence"
  | "sort"
  | "choose"
  | "read"
  | "sweep"
  | "catalogue"
  | "write_draft"
  | "criticise"
  | "narrow"
  | "plan_searches"
  | "run_plan"
  | "rewrite_answer"
  | "finish";

export interface StageData {
  node: StageNode;
}

export interface TurnData {
  id: string;
  status: TurnStatus;
  outcome: string | null;
  latency_ms: number;
}

export type VTDataParts = {
  stage: StageData;
  citations: CitationOut[];
  turn: TurnData;
};

export type VTMessage = UIMessage<never, VTDataParts>;
export type VTChunk = UIMessageChunk<never, VTDataParts>;
