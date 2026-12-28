// The answer: Markdown with inline citation chips.
import { type ComponentProps, useMemo } from "react";
import { type Components, Streamdown } from "streamdown";
import type { CitationOut } from "@/api/types";
import { ANSWER_TAGS, answerMarkdown } from "@/lib/answer";
import { CitationChip } from "./CitationChip";

const NONE: ReadonlySet<number> = new Set();

export function FinalAnswer({ text, citations }: { text: string; citations: CitationOut[] }) {
  const markdown = useMemo(() => answerMarkdown(text, new Set(citations.map((c) => c.label)), NONE), [text, citations]);
  const components = useMemo(
    () =>
      ({
        vtcite: ({ label }: { label?: string }) => {
          const citation = citations.find((c) => c.label === label);
          return citation ? <CitationChip citation={citation} all={citations} /> : null;
        },
        a: ({ children }: ComponentProps<"a">) => <span>{children}</span>, // no outbound links from answers
      }) as Components,
    [citations],
  );
  return (
    <Streamdown mode="static" allowedTags={ANSWER_TAGS} components={components} className="answer text-[1.02rem] leading-[1.75]">
      {markdown}
    </Streamdown>
  );
}
