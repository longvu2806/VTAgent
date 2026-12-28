// The composer's "+" button: upload documents into the organisation's store.
import { PaperclipIcon } from "lucide-react";
import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ACCEPTED, uploadFiles } from "@/features/documents/uploads";

export function AttachMenu() {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPTED}
        hidden
        onChange={(e) => {
          uploadFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      <Tooltip>
        <TooltipTrigger
          render={
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="rounded-full"
              aria-label="Tải tài liệu lên"
              onClick={() => input.current?.click()}
            />
          }
        >
          <PaperclipIcon />
        </TooltipTrigger>
        <TooltipContent>Tải tài liệu PDF hoặc DOCX lên</TooltipContent>
      </Tooltip>
    </>
  );
}
