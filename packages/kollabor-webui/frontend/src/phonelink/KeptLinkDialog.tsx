import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { inStoreDemo } from "@/utils/page-route";

type PhoneShell = { keptLink?: boolean };

export function KeptLinkDialog({ onOpenComputers }: { onOpenComputers: () => void }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!__KOLLAB_STORE_BUILD__ || inStoreDemo(window.location.search)) return;
    const show = () => {
      const shell = (window as Window & { __KOLLAB_APP__?: PhoneShell }).__KOLLAB_APP__;
      if (!shell?.keptLink) return;
      shell.keptLink = false;
      setOpen(true);
    };
    window.addEventListener("kollab:kept-link", show);
    show();
    return () => window.removeEventListener("kollab:kept-link", show);
  }, []);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="border-0" showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>This Phone Is Already Paired</DialogTitle>
          <DialogDescription>It stays paired with its computer. To pair it with another one, open Settings, then Computers, and choose Unpair This Phone.</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)}>Close</Button>
          <Button onClick={() => { setOpen(false); onOpenComputers(); }}>Open Computers</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
