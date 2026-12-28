// Actions shared by the document list and the document page.
import { toast } from "sonner";
import { useDeleteDocument, useMe } from "@/api/client";
import type { DocumentOut } from "@/api/types";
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
import { useUi } from "@/stores/ui";

export const useIsAdmin = () => useMe().data?.role === "admin";

interface DeleteProps {
  document: DocumentOut | null;
  onClose: () => void;
  onDeleted?: () => void;
}

/** Confirm, then delete a document with its versions, its chunks and its files. Administrators only. */
export function DeleteDocumentDialog({ document, onClose, onDeleted }: DeleteProps) {
  const remove = useDeleteDocument();
  const confirm = () =>
    document &&
    remove.mutate(document.id, {
      onSuccess: () => {
        useUi.getState().closeSource();
        onClose();
        onDeleted?.();
        toast.success("Đã xóa tài liệu");
      },
      onError: (e) => toast.error(e.message || "Không xóa được tài liệu. Thử lại."),
    });
  return (
    <AlertDialog open={document !== null} onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Xóa tài liệu?</AlertDialogTitle>
          <AlertDialogDescription>
            “{document?.name}” sẽ bị xóa cùng mọi phiên bản, tệp gốc và chỉ mục tìm kiếm. Không thể hoàn tác.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Hủy</AlertDialogCancel>
          <AlertDialogAction variant="destructive" disabled={remove.isPending} onClick={confirm}>
            Xóa tài liệu
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
