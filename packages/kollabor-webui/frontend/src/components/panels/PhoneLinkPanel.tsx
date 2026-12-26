import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { TickCircleFilled, CopyFilled, ScanFilled, MobileFilled } from "@aliimam/icons";
import type { EngineApi, PhoneLinkOffer, PhoneLinkState } from "@/api";
import { ApiError, errorText } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { HoverHelp } from "@/components/ui/hover-help";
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
import { copyText } from "@/phonelink/copy-link";
import {
  PHONE_LINK_STATE_EVENT,
  phoneAppLinkBridge,
} from "@/phonelink/loader/app-shell";
import { erasePhoneData, OFFLINE_UNPAIR_MESSAGE } from "@/phonelink/erase";
import { responsiveQrSvg } from "@/utils/qr-svg";
import { APP_STORE_URL } from "@/phonelink/version-gate";
import { inPhoneApp } from "@/utils/page-route";

type PhoneLinkPanelProps = {
  api: EngineApi;
  onOpenNetwork: () => void;
};

/** A browser the web UI refuses PhoneLink to (#1901) gets this instead of the setup steps. */
function ManagedOnComputer() {
  return (
    <section className="grid w-full gap-3 px-6 py-6">
      <h3 className="text-lg font-semibold">
        Manage PhoneLink on Your Computer
      </h3>
      <p className="text-muted-foreground text-sm">
        Open PhoneLink in Kollab on your computer to link or remove phones.
      </p>
    </section>
  );
}

/** PhoneLink management, the same on the computer and on a paired phone (#3081). The store
 * phone app adds its own Paired Computer section above it. */
export function PhoneLinkPanel(props: PhoneLinkPanelProps) {
  const paired =
    inPhoneApp(window.location.pathname) && phoneAppLinkBridge() ? <PairedComputerSection /> : null;
  return <PhoneLinkManager {...props} before={paired} />;
}

function lastSeenLabel(lastSeen: number | null, online: boolean): string {
  if (online) return "Last seen just now";
  if (!lastSeen || !Number.isSafeInteger(lastSeen)) return "Last seen unavailable";
  const minutes = Math.max(0, Math.round((Date.now() - lastSeen) / 60_000));
  if (minutes < 1) return "Last seen just now";
  if (minutes < 60) return `Last seen ${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `Last seen ${hours} h ago`;
  return `Last seen ${Math.round(hours / 24)} days ago`;
}

function PairedComputerSection() {
  const bridge = phoneAppLinkBridge();
  const [state, setState] = useState(() => bridge?.getState() ?? {
    online: false,
    computer: { name: null, lastSeen: null },
  });
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!bridge) return;
    const refresh = () => setState(bridge.getState());
    window.addEventListener(PHONE_LINK_STATE_EVENT, refresh);
    return () => window.removeEventListener(PHONE_LINK_STATE_EVENT, refresh);
  }, [bridge]);

  const computerName = state.computer.name?.trim() || "your computer";
  const confirmation = state.online
    ? `Unpair from ${computerName}? This phone loses access and its saved data is erased.`
    : OFFLINE_UNPAIR_MESSAGE;

  const confirmUnpair = async (online: boolean) => {
    setBusy(true);
    setError("");
    try {
      await erasePhoneData(online);
    } catch (reason) {
      setError(errorText(reason));
      setBusy(false);
    }
  };

  return (
    <>
      <section aria-label="Computers" className="grid w-full min-w-0 gap-5 border-b pb-5 mb-5">
        <div className="min-w-0">
          <h3 className="text-lg font-semibold">Paired Computer</h3>
          <p className="text-muted-foreground mt-1 text-sm">
            This phone is linked to one computer.
          </p>
        </div>
        <div className="grid min-w-0 gap-1">
          <p className="text-sm font-medium break-words">{computerName}</p>
          <p className="text-muted-foreground text-xs">
            {state.online ? "Online" : "Offline"} · {lastSeenLabel(state.computer.lastSeen, state.online)}
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          className="text-destructive hover:text-destructive min-h-11 w-full justify-start px-0"
          disabled={busy || !bridge}
          onClick={() => {
            setError("");
            setState(bridge?.getState() ?? state);
            setConfirmOpen(true);
          }}
        >
          Unpair This Phone
        </Button>
        {error ? <p role="alert" className="text-destructive text-sm break-words">{error}</p> : null}
      </section>
      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Unpair This Phone?</AlertDialogTitle>
            <AlertDialogDescription>{confirmation}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={busy || !bridge}
              onClick={(event) => {
                const current = bridge?.getState() ?? state;
                if (current.online !== state.online) {
                  event.preventDefault();
                  setState(current);
                  return;
                }
                void confirmUnpair(state.online);
              }}
            >
              {state.online ? "Erase Data and Unpair" : "Erase Saved Data"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

function lastSeen(seconds: number, now: number) {
  const minutes = Math.max(0, Math.round((now / 1000 - seconds) / 60));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

/** Device-wide pairing. Unmounting drops the invitation QR and its secret. */
function PhoneLinkManager({ api, onOpenNetwork, before }: PhoneLinkPanelProps & { before?: ReactNode }) {
  const [state, setState] = useState<PhoneLinkState | null>(null);
  const [offer, setOffer] = useState<PhoneLinkOffer | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  // The web UI answers 403 to a device that is not the computer (#1901); asking again cannot change that.
  const [elsewhere, setElsewhere] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState<"yes" | "failed" | "">("");
  const [now, setNow] = useState(Date.now());
  const epoch = useRef(0);
  const loading = useRef(false);
  const load = useCallback(
    async (refresh = false) => {
      if (loading.current) return;
      loading.current = true;
      const mine = epoch.current;
      try {
        const next = await api.phoneLinkState(refresh);
        if (mine === epoch.current) {
          setState(next);
          setLoadError("");
        }
      } catch (reason) {
        if (mine !== epoch.current) return;
        if (reason instanceof ApiError && reason.status === 403)
          setElsewhere(true);
        else setLoadError(errorText(reason));
      } finally {
        loading.current = false;
      }
    },
    [api],
  );
  useEffect(() => {
    if (elsewhere) return;
    void load();
    const poll = window.setInterval(() => {
      setNow(Date.now());
      void load();
    }, 3000);
    return () => {
      epoch.current += 1;
      window.clearInterval(poll);
    };
  }, [load, elsewhere]);
  useEffect(() => {
    if (
      offer &&
      state?.phones.some((phone) => phone.id === offer.id && phone.linked)
    )
      setOffer(null);
  }, [state, offer]);
  // Every action disables the panel; only Link a Phone says Creating Code (#3081).
  const [creating, setCreating] = useState(false);
  const run = async (action: () => Promise<void>, linking = false) => {
    setBusy(true);
    setCreating(linking);
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
      setCreating(false);
    }
  };
  useEffect(() => setCopied(""), [offer?.id]);
  const expired = Boolean(offer && now / 1000 >= offer.expires_at);
  const phones = state?.phones ?? [];
  if (elsewhere)
    return before ? (
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-1 pb-4 sm:px-6">
        {before}
        <ManagedOnComputer />
      </div>
    ) : (
      <ManagedOnComputer />
    );
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-1 pb-4 sm:px-6">
      {before}
      <section
        aria-label="PhoneLink"
        className="grid w-full min-w-0 gap-5 pb-3"
      >
        <div className="min-w-0">
          <p className="text-muted-foreground text-sm">
            Open this computer’s Kollab app on your phone. Your agents keep
            running on this computer.
          </p>
        </div>
        <ol className="grid max-w-2xl list-decimal gap-5 pl-5 text-sm marker:text-muted-foreground">
          <li className="min-w-0 pl-1">
            <div className="grid min-w-0 flex-1 gap-3">
              <div>
                <h4 className="text-sm font-medium">Create a QR Code</h4>
                <p className="text-muted-foreground mt-1 text-sm">
                  Choose Link a Phone, then scan the code with your phone’s
                  camera. Kollab opens in Safari or Chrome and loads its app
                  from this computer.
                </p>
                {inPhoneApp(window.location.pathname) ? null : (
                  <p className="text-muted-foreground mt-2 text-sm">
                    On an iPhone you can use the app instead. Get{" "}
                    <a
                      href={APP_STORE_URL}
                      target="_blank"
                      rel="noreferrer"
                      className="text-foreground underline underline-offset-4"
                    >
                      Kollab AI in the App Store
                    </a>
                    , tap Pair a Computer and scan the code there.
                  </p>
                )}
              </div>
              {!offer ? (
                <div className="flex min-w-0 flex-col gap-2 sm:flex-row">
                  <Input
                    aria-label="Phone name"
                    placeholder="Phone Name (Optional)"
                    value={name}
                    maxLength={48}
                    disabled={busy || !state}
                    onChange={(event) => setName(event.target.value)}
                  />
                  <Button
                    disabled={busy || state?.state !== "ready"}
                    className="shrink-0"
                    onClick={() =>
                      void run(async () => {
                        setOffer(await api.linkPhone(name));
                        setName("");
                        await load();
                      }, true)
                    }
                  >
                    <ScanFilled aria-hidden="true" />
                    {creating ? "Creating Code…" : "Link a Phone"}
                  </Button>
                </div>
              ) : (
                <div className="grid justify-items-start gap-3">
                  <p className="text-sm font-medium">{offer.name}</p>
                  {expired ? (
                    <p role="status" className="text-muted-foreground text-sm">
                      This QR code expired. Create a new code to link your
                      phone.
                    </p>
                  ) : (
                    <>
                      <div
                        role="img"
                        aria-label="PhoneLink pairing QR code"
                        className="w-full max-w-56 rounded-lg bg-white p-2 [&_svg]:h-auto [&_svg]:w-full"
                        dangerouslySetInnerHTML={{ __html: responsiveQrSvg(offer.qr_svg) }}
                      />
                      <p className="text-xs">
                        <span className="text-muted-foreground">
                          Computer fingerprint:{" "}
                        </span>
                        <strong className="font-mono tracking-wide">
                          {offer.fingerprint}
                        </strong>
                      </p>
                      <p className="text-muted-foreground text-xs">
                        Your phone shows the same fingerprint. Expires in{" "}
                        {Math.max(
                          1,
                          Math.ceil((offer.expires_at - now / 1000) / 60),
                        )}{" "}
                        min. Keep this invitation private.
                      </p>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          asChild
                          size="sm"
                          className="focus-visible:ring-ring focus-visible:ring-[3px]"
                        >
                          <a href={offer.link} target="_blank" rel="noopener noreferrer">
                            <MobileFilled aria-hidden="true" />
                            Open on This Phone
                          </a>
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          className="focus-visible:ring-ring focus-visible:ring-[3px]"
                          onClick={() =>
                            void copyText(navigator.clipboard, offer.link).then(
                              (ok) => setCopied(ok ? "yes" : "failed"),
                            )
                          }
                        >
                          {copied === "yes" ? (
                            <TickCircleFilled aria-hidden="true" />
                          ) : (
                            <CopyFilled aria-hidden="true" />
                          )}
                          {copied === "yes" ? "Copied" : "Copy Link"}
                        </Button>
                      </div>
                      {copied === "failed" ? (
                        <input
                          readOnly
                          aria-label="Invitation link"
                          value={offer.link}
                          autoFocus
                          onFocus={(event) => event.currentTarget.select()}
                          className="border-input bg-background w-full min-w-0 rounded-md border px-2 py-1 font-mono text-xs"
                        />
                      ) : null}
                      <p className="text-muted-foreground text-xs">
                        This link works for 5 minutes. Only share it with
                        yourself. Nobody gets in until you approve the pairing
                        code on this computer.
                      </p>
                    </>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() =>
                      void run(async () => {
                        setState(await api.revokePhoneLink(offer.id));
                        setOffer(null);
                      })
                    }
                  >
                    Cancel Invitation
                  </Button>
                </div>
              )}
              {!state ? (
                <p role="status" className="text-muted-foreground text-sm">
                  Checking your connection…
                </p>
              ) : state.state !== "ready" ? (
                <div role="status" className="grid justify-items-start gap-2">
                  <p className="text-muted-foreground text-sm">
                    {state.message}
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={
                      state.state === "connect_needed"
                        ? onOpenNetwork
                        : () => void load(true)
                    }
                  >
                    {state.state === "connect_needed"
                      ? "Open Network"
                      : "Try Again"}
                  </Button>
                </div>
              ) : null}
            </div>
          </li>
          <li className="min-w-0 pl-1">
            <h4 className="text-sm font-medium">Approve Your Phone</h4>
            <p className="text-muted-foreground mt-1 text-sm">
              Compare the pairing code and fingerprint on both screens, then approve the phone
              on this computer.
            </p>
          </li>
          <li className="min-w-0 pl-1">
            <div>
              <h4 className="text-sm font-medium">Open Kollab</h4>
              <p className="text-muted-foreground mt-1 text-sm">
                Bookmark Kollab or add it to your Home Screen to come back. Keep
                this computer awake and online to use its agents from anywhere.
              </p>
            </div>
          </li>
        </ol>
        {error || loadError ? (
          <div className="grid justify-items-start gap-2">
            <p role="alert" className="text-destructive text-sm break-words">
              {error || loadError}
            </p>
            {!state ? (
              <Button
                size="sm"
                variant="outline"
                onClick={() => void load(true)}
              >
                Try Again
              </Button>
            ) : null}
          </div>
        ) : null}
        {phones.length ? (
          <section
            aria-label="Your phones"
            className="grid min-w-0 gap-3 border-t pt-4"
          >
            <h4 className="text-sm font-medium">Your Phones</h4>
            {phones.map((phone) => (
              <div key={phone.id} className="grid min-w-0 gap-2 border-t py-3">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium break-words">
                      {phone.name}
                    </p>
                    <p className="text-muted-foreground text-xs">
                      {phone.connected
                        ? "Connected"
                        : phone.linked
                          ? `Offline${phone.last_seen ? ` · Last seen ${lastSeen(phone.last_seen, now)}` : ""}`
                          : phone.expires_at < now / 1000
                            ? "Invitation Expired"
                            : "Waiting for Your Phone"}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy}
                    aria-label={`Revoke Access for ${phone.name}`}
                    onClick={() => {
                      if (
                        phone.linked &&
                        !window.confirm(
                          `Revoke access for ${phone.name}? This phone will lose access to Kollab.`,
                        )
                      )
                        return;
                      void run(async () => {
                        setState(await api.revokePhoneLink(phone.id, phone.linked));
                        if (offer?.id === phone.id) setOffer(null);
                      });
                    }}
                  >
                    Revoke
                  </Button>
                </div>
                {phone.pending.map((pending) => (
                  <div
                    key={pending.key}
                    className="flex flex-wrap items-center gap-3 border-t pt-3"
                  >
                    <span className="text-muted-foreground flex-1 text-xs">
                      Check this code and fingerprint on your phone:{" "}
                      <strong className="text-foreground font-mono tracking-wider">
                        {pending.code}
                      </strong>{" "}
                      <strong className="text-foreground font-mono tracking-wide">
                        {phone.fingerprint}
                      </strong>
                    </span>
                    <Button
                      size="sm"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          setState(
                            await api.approvePhoneLink(phone.id, pending.key, true),
                          );
                        })
                      }
                    >
                      Approve Phone
                    </Button>
                  </div>
                ))}
              </div>
            ))}
          </section>
        ) : null}
        <HoverHelp
          className="text-muted-foreground text-xs"
          side="bottom"
          align="start"
          text="Your phone reaches this computer through your Kollab network. No VPN app or server setup is needed."
        >
          <span>Uses your Kollab connection.</span>
        </HoverHelp>
      </section>
    </div>
  );
}
