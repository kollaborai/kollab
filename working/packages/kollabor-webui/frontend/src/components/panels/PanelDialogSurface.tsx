import type { ReactNode } from "react";
import { DialogContent } from "@/components/ui/dialog";

const SURFACE =
  "isolate flex h-[min(52rem,92dvh)] w-full flex-col gap-0 overflow-hidden rounded-3xl border-0 bg-background p-0 sm:max-w-[min(72rem,94vw,var(--dialog-room))]";

export function PanelDialogSurface({ children }: { children: ReactNode }) {
  return (
    <DialogContent className={SURFACE} overlayClassName="bg-black/70 backdrop-blur-[2px]">
      {children}
    </DialogContent>
  );
}
