import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight2Filled, TickCircleFilled } from "@aliimam/icons";
import type { EngineApi, JobName, Jobs, Loadout, LoadoutUpdate, LoadoutWrite, ModelChoice, Profile } from "@/api";
import { ProviderMark, profileMarkKey } from "@/components/icons/ProviderMark";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { HoverHelp } from "@/components/ui/hover-help";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { AddProviderDialog, DEFAULTS } from "./AddProviderDialog";
import { ModelVisibilityList } from "./ModelVisibilityList";
import { isCustom, isDefaultAnthropicBaseUrl, isHarness } from "./provider-url";
import { AdapterInstall } from "@/components/panels/AdapterInstall";
import { providerProfileLabel } from "@/components/panels/provider-profile-label";

type JobState = "Use" | "Fallback" | "off";
type ConnectionCheck = { phase: "checking" | "success" | "failure"; message: string; installable?: string };
type ProfileDraft = { name: string; provider_profile: string; model: string; effort: string };

const JOBS: { id: JobName; label: string }[] = [
  { id: "default", label: "Default" },
  { id: "voice", label: "Voice" },
  { id: "utility", label: "Utility" },
];
const bullets = "••••••••";
const DEFAULT_SERVER_ADDRESSES: Record<string, string> = {
  anthropic: "https://api.anthropic.com",
  openai: "https://api.openai.com/v1",
  openrouter: "https://openrouter.ai/api/v1",
  gemini: "https://generativelanguage.googleapis.com",
};
const serverAddress = (profile: Profile) => {
  if (profile.base_url) return profile.base_url;
  const address = DEFAULT_SERVER_ADDRESSES[profile.provider?.toLowerCase() ?? ""];
  return address ? `Default (${address.replace(/^https:\/\//, "")})` : "Not Set";
};
const messageOf = (reason: unknown) => {
  if (!(reason instanceof Error)) return String(reason);
  const detail = (reason as Error & { body?: { detail?: unknown } }).body?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (detail && typeof detail === "object") {
    const messages = Object.values(detail).filter((item): item is string => typeof item === "string");
    if (messages.length) return messages.join(" ");
  }
  return reason.message;
};
const providerLabel = (profile: Profile) => {
  if (isHarness(profile)) return "Harness";
  if (isCustom(profile)) return "Custom Endpoint";
  const provider = profile.provider || "Direct Connection";
  return DEFAULTS[provider.toLowerCase()] ?? `${provider.slice(0, 1).toUpperCase()}${provider.slice(1)} API`;
};
// A Provider's models: what the pickers offer, plus its own model and the ones switched off (#2343).
const providerModels = (profile: Profile, choices: ModelChoice[]) => [...new Set([
  ...choices.filter((choice) => choice.profile === profile.name).map((choice) => choice.model || profile.model || ""),
  ...(isHarness(profile) ? [] : [profile.model ?? "", ...(profile.hidden_models ?? [])]),
].filter(Boolean))];
const countModels = (profile: Profile, choices: ModelChoice[]) => providerModels(profile, choices).length;
const jobState = (jobs: Jobs, job: JobName, profile: string): JobState => {
  if (jobs[job]?.use === profile) return "Use";
  if (jobs[job]?.fallback === profile) return "Fallback";
  return "off";
};

/** A list missing from an engine answer reads as empty; rendering it undefined blanks the whole app. */
const listOf = <T,>(value: T[] | undefined): T[] => (Array.isArray(value) ? value : []);

/** The adapter a harness runs. The engine masks saved command arguments, so the mask is never shown (#2698). */
function harnessCommand(profile: Profile): string {
  const first = profile.acp_command?.[0] ?? "";
  return profile.acp_adapter || (first === bullets ? "" : first);
}

// Sign-in state proved by a harness check or the local OAuth login (#2342).
const SIGN_IN_LABEL: Record<string, string> = { signed_in: "Signed In", not_signed_in: "Not Signed In" };

export function Providers({ api, onAddProvider, onProfilesChanged, addProviderRequest, remote = false, readOnly = false }: { api: EngineApi; onAddProvider?: () => void; onProfilesChanged?: () => void; addProviderRequest?: number; remote?: boolean; readOnly?: boolean }) {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [choices, setChoices] = useState<ModelChoice[]>([]);
  const [loadouts, setLoadouts] = useState<Loadout[]>([]);
  const [jobs, setJobs] = useState<Jobs>({
    default: { use: "", fallback: "" },
    voice: { use: "", fallback: "" },
    utility: { use: "", fallback: "" },
  });
  const jobsRef = useRef(jobs);
  const jobsRevisionRef = useRef(0);
  const jobsWriteQueueRef = useRef(Promise.resolve());
  const hiddenModelsQueueRef = useRef(Promise.resolve());
  const [selectedName, setSelectedName] = useState("");
  const [modelSearch, setModelSearch] = useState("");
  const [mobileJob, setMobileJob] = useState<JobName>("default");
  const [mobileDetailOpen, setMobileDetailOpen] = useState(false);
  const [confirmation, setConfirmation] = useState<{ kind: "provider" | "profile"; name: string } | null>(null);
  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const [editingName, setEditingName] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [connectionChecks, setConnectionChecks] = useState<Record<string, ConnectionCheck>>({});
  const checkSequenceRef = useRef(0);
  const checkInFlightRef = useRef(new Map<string, number>());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [providerDialogOpen, setProviderDialogOpen] = useState(false);
  const [editingProvider, setEditingProvider] = useState<Profile | null>(null);
  const [providerInitialStep, setProviderInitialStep] = useState<"provider" | "name" | "connect">("provider");
  const feedbackRef = useRef<HTMLParagraphElement | null>(null);
  // `/add-provider` opens Settings here with the dialog already open; each request opens it once.
  const handledAddRequest = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (addProviderRequest === undefined || handledAddRequest.current === addProviderRequest) return;
    handledAddRequest.current = addProviderRequest;
    setEditingProvider(null);
    setProviderInitialStep("provider");
    setProviderDialogOpen(true);
  }, [addProviderRequest]);
  const openAddProvider = () => { setEditingProvider(null); setProviderInitialStep("provider"); setProviderDialogOpen(true); onAddProvider?.(); };

  useEffect(() => {
    if (error || notice) feedbackRef.current?.scrollIntoView({ block: "nearest" });
  }, [error, notice]);

  const reload = useCallback(async () => {
    const jobsRevision = jobsRevisionRef.current;
    setLoading(true);
    setError("");
    try {
      const [profileResult, loadoutResult, jobResult] = await Promise.all([
        api.listProfiles(), api.listLoadouts(), jobsWriteQueueRef.current.then(() => api.getJobs()),
      ]);
      const addedProfiles = profileResult.profiles.filter((profile) => !profile.is_builtin);
      setProfiles(addedProfiles);
      setLoadouts(listOf(loadoutResult?.loadouts));
      if (jobResult && typeof jobResult === "object" && jobsRevisionRef.current === jobsRevision) {
        jobsRef.current = jobResult;
        setJobs(jobResult);
      }
      setSelectedName((current) => addedProfiles.some((profile) => profile.name === current)
        ? current : addedProfiles[0]?.name ?? "");
      try {
        setChoices(listOf((await api.listModelChoices())?.choices));
      } catch {
        setChoices([]);
      }
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setLoading(false);
    }
  }, [api]);
  useEffect(() => { void reload(); }, [reload]);
  const reloadAndNotify = async () => { await reload(); onProfilesChanged?.(); };

  const selected = profiles.find((profile) => profile.name === selectedName) ?? null;

  const selectedCheck = selected ? connectionChecks[selected.name] : undefined;
  const selectedCheckPending = selectedCheck?.phase === "checking";
  const checkRef = useRef<HTMLParagraphElement | null>(null);
  useEffect(() => {
    if (selectedCheck) checkRef.current?.scrollIntoView({ block: "nearest" });
  }, [selectedCheck]);
  const invalidateConnectionCheck = (profileName: string) => {
    checkSequenceRef.current += 1;
    checkInFlightRef.current.delete(profileName);
    setConnectionChecks((current) => {
      const next = { ...current };
      delete next[profileName];
      return next;
    });
  };
  // Each switch saves at once, in order; the list shows the change before the engine answers (#2343).
  const saveHiddenModels = (name: string, hidden: string[]) => {
    setProfiles((current) => current.map((item) => item.name === name ? { ...item, hidden_models: hidden } : item));
    hiddenModelsQueueRef.current = hiddenModelsQueueRef.current.then(async () => {
      try {
        await api.updateProfile(name, { hidden_models: hidden });
        setChoices(listOf((await api.listModelChoices())?.choices));
      } catch (reason) {
        await reload();
        setError(messageOf(reason));
      }
    });
  };
  const saveDefaultModel = (name: string, model: string, hidden: string[]) => {
    const remaining = hidden.filter((item) => item !== model);
    setProfiles((current) => current.map((item) => item.name === name ? { ...item, model, hidden_models: remaining } : item));
    hiddenModelsQueueRef.current = hiddenModelsQueueRef.current.then(async () => {
      try {
        await api.updateProfile(name, { model, ...(remaining.length !== hidden.length ? { hidden_models: remaining } : {}) });
        setChoices(listOf((await api.listModelChoices())?.choices));
      } catch (reason) {
        await reload();
        setError(messageOf(reason));
      }
    });
  };
  useEffect(() => { setModelSearch(""); }, [selectedName]);
  const harnesses = useMemo(() => profiles.filter(isHarness), [profiles]);
  const direct = useMemo(() => profiles.filter((profile) => !isHarness(profile)), [profiles]);
  const runsOn = (loadout: Loadout) => [providerProfileLabel(loadout.provider_profile), loadout.model, loadout.effort].filter(Boolean).join(" · ");
  const draftProvider = draft ? profiles.find((profile) => profile.name === draft.provider_profile) : undefined;
  const draftModels = draft ? [...new Set([...choices.filter((choice) => choice.profile === draft.provider_profile).map((choice) => choice.model), draft.model].filter(Boolean))] : [];

  const stepJob = async (loadout: Loadout, job: JobName) => {
    const current = jobState(jobsRef.current, job, loadout.name);
    const body = current === "off"
      ? { [job]: { use: loadout.name } }
      : current === "Use"
        ? { [job]: { use: "", fallback: loadout.name } }
        : { [job]: { fallback: "" } };
    const nextJobs: Jobs = {
      ...jobsRef.current,
      [job]: { ...jobsRef.current[job], ...body[job] },
    };
    const revision = ++jobsRevisionRef.current;
    jobsRef.current = nextJobs;
    setJobs(nextJobs);
    setError("");
    jobsWriteQueueRef.current = jobsWriteQueueRef.current.then(async () => {
      let errorMessage: string | null = null;
      try {
        await api.putJobs(body);
      } catch (reason) {
        errorMessage = messageOf(reason);
      }
      try {
        const savedJobs = await api.getJobs();
        if (jobsRevisionRef.current === revision) {
          jobsRef.current = savedJobs;
          setJobs(savedJobs);
        }
      } catch (reason) {
        errorMessage ??= messageOf(reason);
      }
      if (jobsRevisionRef.current === revision) setError(errorMessage ?? "");
      if (errorMessage === null) onProfilesChanged?.();
    });
  };

  const openNew = () => {
    setEditingName(null);
    setDraft({ name: "", provider_profile: profiles.find((profile) => !isHarness(profile))?.name ?? profiles[0]?.name ?? "", model: "", effort: "" });
    setError("");
  };
  const openEdit = (loadout: Loadout) => {
    setEditingName(loadout.name);
    setDraft({ name: loadout.name, provider_profile: loadout.provider_profile, model: loadout.model, effort: loadout.effort ?? "" });
    setError("");
  };
  const saveDraft = async () => {
    if (!draft) return;
    const body = {
      provider_profile: draft.provider_profile,
      model: draft.model.trim(),
      effort: draft.effort,
    };
    setSaving(true);
    setError("");
    try {
      if (editingName) {
        const renamed = draft.name.trim() !== editingName ? { new_name: draft.name.trim() } : {};
        await api.updateLoadout(editingName, { ...body, ...renamed } satisfies LoadoutUpdate);
      } else {
        await api.createLoadout({ name: draft.name.trim(), ...body } satisfies LoadoutWrite);
      }
      setDraft(null);
      setEditingName(null);
      await reloadAndNotify();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };
  const deleteDraft = async () => {
    if (!editingName) return;
    setSaving(true);
    setError("");
    try {
      await api.deleteLoadout(editingName);
      setDraft(null);
      setEditingName(null);
      await reloadAndNotify();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };
  const removeProvider = async () => {
    if (!selected) return;
    invalidateConnectionCheck(selected.name);
    setSaving(true);
    setError("");
    try {
      await api.deleteProfile(selected.name);
      await reloadAndNotify();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };
  const checkConnection = async () => {
    if (!selected || checkInFlightRef.current.has(selected.name)) return;
    const profileName = selected.name;
    const request = ++checkSequenceRef.current;
    checkInFlightRef.current.set(profileName, request);
    setConnectionChecks((current) => ({
      ...current,
      [profileName]: { phase: "checking", message: "Checking connection…" },
    }));
    setNotice("");
    setError("");
    try {
      const result = await api.testProfile(profileName);
      if (checkInFlightRef.current.get(profileName) !== request) return;
      setConnectionChecks((current) => ({
        ...current,
        [profileName]: {
          phase: result.success ? "success" : "failure",
          message: result.message || result.error || (result.success ? "Connection checked." : "Connection check failed."),
          ...(result.installable ? { installable: result.installable } : {}),
        },
      }));
      // Feedback is already visible. Refresh the provider list and catalog independently.
      void (async () => {
        try {
          const refreshed = await api.listProfiles();
          if (request !== checkSequenceRef.current) return;
          setProfiles(refreshed.profiles.filter((profile) => !profile.is_builtin));
          if (result.success) {
            try {
              const catalog = await api.listModelChoices("", true);
              if (request === checkSequenceRef.current) setChoices(listOf(catalog?.choices));
            } catch {
              if (request === checkSequenceRef.current) setChoices([]);
            }
          }
        } catch (reason) {
          if (request === checkSequenceRef.current) setError(messageOf(reason));
        }
      })();
    } catch (reason) {
      if (checkInFlightRef.current.get(profileName) === request) {
        setConnectionChecks((current) => ({
          ...current,
          [profileName]: { phase: "failure", message: messageOf(reason) },
        }));
      }
    } finally {
      if (checkInFlightRef.current.get(profileName) === request) {
        checkInFlightRef.current.delete(profileName);
      }
    }
  };

  const providerRows = (items: Profile[]) => items.map((profile) => {
    const count = countModels(profile, choices);
    const kind = providerLabel(profile);
    const markKey = profileMarkKey(profile);
    const subtitle = isHarness(profile) ? harnessCommand(profile) || "ACP" : kind;
    const signIn = SIGN_IN_LABEL[profile.sign_in_status ?? ""] ?? "";
    return (
      <button key={profile.name} type="button" onClick={() => { setSelectedName(profile.name); setNotice(""); setMobileDetailOpen(true); }}
        aria-label={providerProfileLabel(profile.name)}
        aria-pressed={selectedName === profile.name}
        className={`flex min-h-11 min-w-0 w-full flex-col items-start gap-0.5 rounded-xl px-3 py-2.5 text-left transition-colors pointer-coarse:min-h-11 ${selectedName === profile.name ? "bg-muted" : "bg-muted/50 hover:bg-muted"}`}>
        <span className="flex w-full min-w-0 items-center gap-2"><ProviderMark id={markKey} /><span className="truncate text-sm font-semibold">{providerProfileLabel(profile.name)}</span>{signIn ? <span className="text-muted-foreground ml-auto shrink-0 text-xs">{signIn}</span> : null}<ArrowRight2Filled aria-hidden="true" className={`${signIn ? "" : "ml-auto "}size-4 shrink-0 text-muted-foreground md:hidden`} /></span>
        <span className={`text-muted-foreground truncate text-xs ${isHarness(profile) ? "font-mono" : ""}`}>{subtitle}{count ? ` · ${count} model${count === 1 ? "" : "s"}` : ""}</span>
      </button>
    );
  });

  if (loading && profiles.length === 0 && !error) {
    return <div className="grid flex-1 grid-cols-1 gap-4 px-4 pt-2 sm:px-6 lg:grid-cols-[260px_minmax(0,1fr)]" aria-label="Loading Providers"><div className="flex flex-col gap-2">{[0, 1, 2].map((row) => <Skeleton key={row} className="h-14 w-full rounded-xl" />)}</div><Skeleton className="hidden h-72 w-full rounded-xl lg:block" /></div>;
  }
  if (!profiles.length && !loading) {
    return (
      <>
        <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
          {error ? <p role="alert" className="text-destructive text-sm">{error}</p> : null}
          <section className="bg-muted/50 flex max-w-2xl flex-col items-start gap-3 rounded-xl p-6">
            <h2 className="text-sm font-semibold">No Providers Yet</h2>
            <p className="text-muted-foreground text-sm">Add an agent app you already use, or connect Kollab straight to a model API.</p>
            <Button type="button" className="pointer-coarse:min-h-11" disabled={remote || readOnly} onClick={openAddProvider}>Add Provider</Button>
          </section>
        </div>
        <AddProviderDialog api={api} profiles={profiles} hasProfile={loadouts.length > 0} open={providerDialogOpen} profile={editingProvider} onOpenChange={setProviderDialogOpen} onSaved={reloadAndNotify} />
      </>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-7 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      {error ? <p ref={feedbackRef} role="alert" className="text-destructive text-sm break-words">{error}</p> : null}
      {notice ? <p ref={feedbackRef} role="status" className="text-sm">{notice}</p> : null}
      <section className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <div className={`min-w-0 flex-col gap-3 ${mobileDetailOpen ? "hidden md:flex" : "flex"}`}>
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">Providers</h2>
            <Button type="button" size="sm" variant="secondary" aria-label="Add Provider" disabled={remote || readOnly} onClick={openAddProvider}>＋ Add Provider</Button>
          </div>
          {harnesses.length ? <div className="flex flex-col gap-1.5"><h3 className="text-muted-foreground text-xs font-semibold">Harnesses</h3>{providerRows(harnesses)}</div> : null}
          {direct.length ? <div className="flex flex-col gap-1.5"><h3 className="text-muted-foreground text-xs font-semibold">Direct Connections</h3>{providerRows(direct)}</div> : null}
        </div>
        {selected ? (
          <section className={`bg-muted/50 min-w-0 flex-col overflow-hidden rounded-xl p-4 sm:p-5 max-md:h-[calc(100dvh-3.5rem)] max-md:min-h-0 max-md:rounded-none max-md:bg-background max-md:p-0 ${mobileDetailOpen ? "flex" : "hidden md:flex"}`} aria-label={`${providerProfileLabel(selected.name)} Provider Details`}>
            <div className="min-h-0 flex-1 space-y-4 overflow-y-auto max-md:pt-2 max-md:pb-4">
            <div className="-mt-2 md:hidden"><Button type="button" size="sm" variant="ghost" className="min-h-11 px-1" onClick={() => setMobileDetailOpen(false)}>‹ Providers</Button></div>
            <div className="flex items-start justify-between gap-3 md:flex-col md:items-stretch">
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-semibold">{providerProfileLabel(selected.name)}</h2>
                <p className="text-muted-foreground text-xs">{isHarness(selected) ? `Harness · ${[SIGN_IN_LABEL[selected.sign_in_status ?? ""], selected.description || "Agent app started over ACP. It brings its own tools and sign-in."].filter(Boolean).join(" · ")}` : isCustom(selected) ? `Custom Endpoint · ${[SIGN_IN_LABEL[selected.sign_in_status ?? ""], selected.description || "Any server that speaks the OpenAI or Anthropic API."].filter(Boolean).join(" · ")}` : `Direct Connection · ${[SIGN_IN_LABEL[selected.sign_in_status ?? ""], selected.description || "Kollab runs the model on its own engine."].filter(Boolean).join(" · ")}`}</p>
              </div>
              <div className="flex shrink-0 items-center gap-2 md:self-end">
                <Button type="button" size="sm" variant="secondary" className="pointer-coarse:min-h-11 pointer-coarse:min-w-11" disabled={remote || readOnly} onClick={() => { invalidateConnectionCheck(selected.name); setEditingProvider(selected); setProviderInitialStep(isHarness(selected) ? "connect" : "name"); setProviderDialogOpen(true); }}>Edit</Button>
                <div className="hidden items-center gap-2 md:flex">
                  <Button type="button" size="sm" variant="secondary" disabled={remote || selectedCheckPending} onClick={() => void checkConnection()}>{selectedCheckPending ? "Checking…" : "Check Connection"}</Button>
                  <Button type="button" size="sm" variant="ghost" disabled={saving || readOnly} onClick={() => setConfirmation({ kind: "provider", name: selected.name })}>Remove</Button>
                </div>
              </div>
            </div>
            {selectedCheck ? <p ref={checkRef} role={selectedCheck.phase === "failure" ? "alert" : "status"} aria-live="polite" className={`text-sm break-words ${selectedCheck.phase === "failure" ? "text-destructive" : ""}`}>{selectedCheck.message}</p> : null}
            {selectedCheck?.installable ? <AdapterInstall api={api} adapter={selectedCheck.installable} onInstalled={() => { void checkConnection(); }} /> : null}
            {isHarness(selected) ? (
              <>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div><h3 className="mb-1 text-xs font-semibold">ACP Command</h3><p className="bg-input/30 break-all rounded-lg px-3 py-2 font-mono text-sm">{harnessCommand(selected) || selected.provider}</p></div>
                <div><h3 className="mb-1 text-xs font-semibold">Arguments</h3><p className="bg-input/30 break-all rounded-lg px-3 py-2 font-mono text-sm">{selected.acp_command?.[0] === bullets ? bullets : selected.acp_command?.slice(1).join(" ") || "—"}</p></div>
                </div>
                <p className="text-xs text-muted-foreground">Command and arguments stay private. Edit to replace the complete command.</p>
                <div>
                  <h3 className="mb-1 text-xs font-semibold">Environment Variables</h3>
                  {selected.env_keys?.length ? <div className="bg-input/30 flex min-w-0 max-w-full flex-wrap gap-x-4 gap-y-2 rounded-lg px-3 py-2 text-sm">
                    {selected.env_keys.map((key) => <span key={key} className="flex min-w-0 max-w-full flex-wrap font-mono"><span className="min-w-0 max-w-full break-all">{key}</span><span className="text-muted-foreground px-2">=</span><span className="text-muted-foreground">{bullets}</span></span>)}
                  </div> : <p className="text-muted-foreground bg-input/30 rounded-lg px-3 py-2 text-sm">None</p>}
                  <Button type="button" size="sm" variant="secondary" className="mt-2 pointer-coarse:min-h-11" disabled={remote || readOnly} onClick={() => { invalidateConnectionCheck(selected.name); setEditingProvider(selected); setProviderInitialStep("connect"); setProviderDialogOpen(true); }}>Add Variable</Button>
                </div>
                <div><h3 className="text-xs font-semibold">Models</h3><p className="text-muted-foreground mt-1 text-sm">The harness lists its own models: {countModels(selected, choices)} found when Kollab last asked it.</p></div>
              </>
            ) : isCustom(selected) ? (
              <>
                <div><h3 className="mb-2 text-xs font-semibold">API Format</h3><div role="group" aria-label="API Format" className="flex gap-4">{(["OpenAI Format", "Anthropic Format"] as const).map((format) => { const active = (selected.provider?.toLowerCase().includes("anthropic") ? "Anthropic Format" : "OpenAI Format") === format; return <div key={format} aria-current={active ? "true" : undefined} className={`flex items-center gap-1 border-b-2 px-2 pb-2 text-sm ${active ? "border-highlight font-semibold" : "border-transparent text-muted-foreground"}`}>{format}</div>; })}</div></div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div><h3 className="mb-1 text-xs font-semibold">Base URL</h3><p className="bg-input/30 break-all rounded-lg px-3 py-2 font-mono text-sm">{selected.base_url || "Not Set"}</p></div>
                  <div><h3 className="mb-1 text-xs font-semibold">API Key</h3><p className="bg-input/30 text-muted-foreground rounded-lg px-3 py-2 text-sm">{selected.api_key_set ? bullets : "Not set (optional)"}</p></div>
                </div>
              </>
            ) : (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div><h3 className="mb-1 text-xs font-semibold">API Key</h3><p className="bg-input/30 text-muted-foreground rounded-lg px-3 py-2 text-sm">{selected.api_key_set ? bullets : "Not set"}</p></div>
                <div><h3 className="mb-1 text-xs font-semibold">Server Address</h3><p className="bg-input/30 break-all rounded-lg px-3 py-2 font-mono text-sm">{serverAddress(selected)}</p></div>
              </div>
            )}
            {!isHarness(selected) ? (() => {
              const models = providerModels(selected, choices);
              return <div className="space-y-2" aria-label="Models">
                <div className="flex items-center justify-between gap-3"><h3 className="text-xs font-semibold">Models <span className="text-muted-foreground font-normal">{models.length}</span></h3><Button type="button" size="sm" variant="ghost" className="pointer-coarse:min-h-11" disabled={remote || selectedCheckPending} onClick={() => void checkConnection()}>{selectedCheckPending ? "Checking…" : "Refresh Catalog"}</Button></div>
                <ModelVisibilityList readOnly={readOnly} models={models} hidden={selected.hidden_models ?? []} defaultModel={selected.model ?? ""} search={modelSearch} onSearch={setModelSearch} onHiddenChange={(hidden) => saveHiddenModels(selected.name, hidden)} onDefaultChange={(model) => saveDefaultModel(selected.name, model, selected.hidden_models ?? [])} className="bg-input/30" rowClassName="min-h-11" />
                {models.length ? null : <p className="text-muted-foreground text-sm">No known models yet.</p>}
              </div>;
            })() : null}
            </div>
            <div className="flex shrink-0 flex-col gap-1 border-t bg-background/95 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur md:hidden">
              <Button type="button" aria-label="Phone Check Connection" className="min-h-11 w-full" variant="secondary" disabled={remote || selectedCheckPending} onClick={() => void checkConnection()}>{selectedCheckPending ? "Checking…" : "Check Connection"}</Button>
              <Button type="button" aria-label="Remove Provider" className="min-h-11 self-center" variant="ghost" disabled={saving || readOnly} onClick={() => setConfirmation({ kind: "provider", name: selected.name })}>Remove Provider</Button>
            </div>
          </section>
        ) : null}
      </section>

      <section className={`flex min-w-0 flex-col gap-3 ${mobileDetailOpen ? "max-md:hidden" : ""}`} aria-label="Profiles">
        <div className="flex items-start justify-between gap-3">
          <div><h2 className="text-sm font-semibold"><HoverHelp className="[&>button]:pointer-coarse:min-h-11 [&>button]:pointer-coarse:min-w-11 [&>button]:inline-flex [&>button]:items-center [&>button]:justify-center" text="Default is for standard chats. Voice powers spoken conversations. Utility is intended for short background tasks."><span>Profiles</span></HoverHelp></h2><p className="text-muted-foreground mt-1 text-xs">Tap or click a job cell to set Use, then Fallback, then off.</p></div>
          <Button type="button" size="sm" variant="secondary" aria-label="New Profile" disabled={readOnly} onClick={openNew}>＋ New Profile</Button>
        </div>
        {loadouts.length ? (
          <div className="lg:hidden">
            <Tabs value={mobileJob} onValueChange={(value) => setMobileJob(value as JobName)} className="mb-2">
              <TabsList aria-label="Profile Job" className="w-full justify-start border-b">
                {JOBS.map((job) => <TabsTrigger key={job.id} value={job.id} className="flex-none px-2.5">{job.label}</TabsTrigger>)}
              </TabsList>
            </Tabs>
            <div className="flex flex-col gap-1.5">
              {loadouts.map((loadout) => {
                const state = jobState(jobs, mobileJob, loadout.name);
                const label = state === "off" ? "—" : state;
                return <div key={loadout.name} className="bg-muted/50 flex items-center justify-between gap-3 rounded-xl px-3 py-2.5">
                  <div className="min-w-0"><p className="truncate text-sm font-semibold">{loadout.name}</p><p className="text-muted-foreground truncate text-xs">{runsOn(loadout)}</p></div>
                  <button type="button" aria-label={`${loadout.name} ${JOBS.find((job) => job.id === mobileJob)?.label} ${state}`} disabled={readOnly} onClick={() => void stepJob(loadout, mobileJob)} className={`min-h-11 min-w-11 rounded-md px-2 text-sm font-medium ${state === "Use" ? "text-highlight" : ""}`}>{state === "Use" ? <><TickCircleFilled aria-hidden="true" className="mr-1 inline size-4" />{label}</> : label}</button>
                </div>;
              })}
            </div>
          </div>
        ) : null}
        {loadouts.length ? (
          <div className="hidden overflow-x-auto lg:block">
            <div className="min-w-[700px]">
              <div data-testid="profile-job-header" className="text-muted-foreground grid grid-cols-[minmax(240px,1fr)_repeat(3,100px)_64px] gap-1 px-3 pb-1 text-xs">
                <span>Profile</span>{JOBS.map((job) => <span key={job.id} className="text-center">{job.label}</span>)}<span />
              </div>
              <div className="flex flex-col gap-1">
                {loadouts.map((loadout) => (
                  <div key={loadout.name} data-testid="profile-job-row" className="bg-muted/50 grid grid-cols-[minmax(240px,1fr)_repeat(3,100px)_64px] items-center gap-1 rounded-xl px-3 py-2.5">
                    <div className="min-w-0"><p className="truncate text-sm font-semibold">{loadout.name}</p><p className="text-muted-foreground truncate text-xs">{runsOn(loadout)}</p></div>
                    {JOBS.map((job) => {
                      const state = jobState(jobs, job.id, loadout.name);
                      const label = state === "off" ? "—" : state;
                      return <button key={job.id} type="button" aria-label={`${loadout.name} ${job.label} ${state}`} disabled={readOnly} onClick={() => void stepJob(loadout, job.id)} className={`min-h-11 rounded-md px-2 text-center text-sm font-medium hover:bg-background/70 pointer-coarse:min-w-11 ${state === "Use" ? "text-highlight" : ""}`}>{state === "Use" ? <><TickCircleFilled aria-hidden="true" className="mr-1 inline size-4" />{label}</> : label}</button>;
                    })}
                    <Button type="button" variant="ghost" size="sm" disabled={readOnly} onClick={() => openEdit(loadout)}>Edit</Button>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : <p className="text-muted-foreground py-2 text-sm">No Profiles yet.</p>}
        <p className="text-muted-foreground text-xs">Utility: session titles and other short chores.</p>
      </section>

      {draft ? <Dialog open onOpenChange={(open) => { if (!open) { setDraft(null); setError(""); } }}>
        <DialogContent className="max-h-[calc(100dvh-2*var(--safe-top))] w-full max-w-2xl overflow-y-auto">
          <DialogHeader><DialogTitle>{editingName ? "Edit Profile" : "New Profile"}</DialogTitle></DialogHeader>
            <label className="grid gap-1.5 text-sm font-medium">Profile Name<Input aria-label="Profile Name" className="pointer-coarse:min-h-11" value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} /></label>
            <label className="grid gap-1.5 text-sm font-medium">Provider<Select value={draft.provider_profile} onValueChange={(value) => setDraft({ ...draft, provider_profile: value, model: "" })}><SelectTrigger aria-label="Provider" className="w-full font-normal pointer-coarse:min-h-11"><SelectValue placeholder="Choose Provider" /></SelectTrigger><SelectContent>{profiles.map((profile) => <SelectItem className="pointer-coarse:min-h-11" key={profile.name} value={profile.name}>{providerProfileLabel(profile.name)}</SelectItem>)}</SelectContent></Select></label>
            <div className="grid gap-1.5"><label className="grid gap-1.5 text-sm font-medium">Model<Select value={draft.model} onValueChange={(value) => setDraft({ ...draft, model: value })}><SelectTrigger aria-label="Model" className="w-full font-normal pointer-coarse:min-h-11"><SelectValue placeholder="Choose a model" /></SelectTrigger><SelectContent>{draftModels.map((model) => <SelectItem className="pointer-coarse:min-h-11" key={model} value={model}>{model}</SelectItem>)}</SelectContent></Select></label>{draftProvider && isHarness(draftProvider) && draftModels.length === 0 ? <p className="text-muted-foreground text-sm">This harness may need sign-in before it lists models.</p> : null}</div>
            <label className="grid gap-1.5 text-sm font-medium">Effort<Select value={draft.effort || "none"} onValueChange={(value) => setDraft({ ...draft, effort: value === "none" ? "" : value })}><SelectTrigger aria-label="Effort" className="w-full font-normal pointer-coarse:min-h-11"><SelectValue /></SelectTrigger><SelectContent><SelectItem className="pointer-coarse:min-h-11" value="none">None</SelectItem>{["minimal", "low", "medium", "high", "xhigh", "max", "ultra"].map((effort) => <SelectItem className="pointer-coarse:min-h-11" key={effort} value={effort}>{effort[0].toUpperCase() + effort.slice(1)}</SelectItem>)}</SelectContent></Select></label>
            {error ? <p role="alert" className="text-destructive text-sm">{error}</p> : null}
            <div className="flex flex-wrap justify-between gap-2">
              {editingName ? <Button type="button" variant="destructive" disabled={saving || readOnly} onClick={() => setConfirmation({ kind: "profile", name: editingName })}>Delete</Button> : <span />}
              <div className="flex gap-2"><Button type="button" variant="ghost" className="pointer-coarse:min-h-11" onClick={() => { setDraft(null); setError(""); }}>Cancel</Button><Button type="button" className="pointer-coarse:min-h-11" disabled={readOnly || saving || !draft.name.trim() || !draft.provider_profile || !draft.model.trim()} onClick={() => void saveDraft()}>Save Profile</Button></div>
            </div>
        </DialogContent>
      </Dialog> : null}
      <AddProviderDialog api={api} profiles={profiles} hasProfile={loadouts.length > 0} open={providerDialogOpen} profile={editingProvider} initialStep={providerInitialStep} onOpenChange={(open) => { setProviderDialogOpen(open); if (!open) setProviderInitialStep("provider"); }} onSaved={reloadAndNotify} />
      <AlertDialog open={confirmation !== null} onOpenChange={(open) => { if (!open) setConfirmation(null); }}>
        <AlertDialogContent className="w-full max-w-2xl">
          <AlertDialogHeader><AlertDialogTitle>{confirmation ? `Remove ${confirmation.name}?` : "Confirm removal"}</AlertDialogTitle><AlertDialogDescription>{confirmation?.kind === "provider" ? <>{loadouts.filter((loadout) => loadout.provider_profile === confirmation.name).length ? <>These Profiles use this provider: {loadouts.filter((loadout) => loadout.provider_profile === confirmation.name).map((loadout) => loadout.name).join(", ")}. Remove them too? </> : null}This cannot be undone.</> : "This cannot be undone."}</AlertDialogDescription></AlertDialogHeader>
          <AlertDialogFooter><AlertDialogCancel className="pointer-coarse:min-h-11">Cancel</AlertDialogCancel><AlertDialogAction variant="destructive" className="pointer-coarse:min-h-11" disabled={readOnly} onClick={() => { if (confirmation?.kind === "profile") void deleteDraft(); else if (confirmation?.kind === "provider") void removeProvider(); setConfirmation(null); }}>Remove</AlertDialogAction></AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
