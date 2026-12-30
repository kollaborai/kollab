import { useEffect, useMemo, useRef, useState } from "react";
import { CopyFilled, Server, SquareTerminal, TickCircleFilled } from "@aliimam/icons";
import { ApiError, type EngineApi, type Profile, type ProfileUpdate, type ProfileWrite } from "@/api";
import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { ProviderMark } from "@/components/icons/ProviderMark";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ModelVisibilityList } from "./ModelVisibilityList";
import { isDefaultAnthropicBaseUrl } from "./provider-url";
import { AdapterInstall } from "@/components/panels/AdapterInstall";
import { copyText } from "@/phonelink/copy-link";

type Step = "provider" | "name" | "connect";
const REDACTED_ACP_COMMAND = "••••••••";
type ProviderKind = "claude-code" | "codex" | "opencode" | "antigravity" | "acp" | "anthropic" | "openai" | "openai_responses" | "openrouter" | "gemini" | "azure" | "custom";
type ProviderChoice = { id: ProviderKind; label: string; subtitle: string; kind: "harness" | "key" | "signin" | "custom"; provider: string; adapter?: string; args?: string; connectionDescription: string };

const CHOICES: ProviderChoice[] = [
  { id: "claude-code", label: "Claude Code", subtitle: "Anthropic agent app", kind: "harness", provider: "acp", adapter: "claude-agent-acp", connectionDescription: "Harness · Agent app started over ACP. It brings its own tools and sign-in." },
  { id: "codex", label: "Codex", subtitle: "OpenAI agent app", kind: "harness", provider: "acp", adapter: "codex-acp", connectionDescription: "Harness · Agent app started over ACP. It brings its own tools and sign-in." },
  { id: "opencode", label: "OpenCode", subtitle: "Open-source agent app", kind: "harness", provider: "acp", adapter: "opencode", args: "acp", connectionDescription: "Harness · Agent app started over ACP. It brings its own tools and sign-in." },
  { id: "antigravity", label: "Antigravity CLI", subtitle: "Google agent app", kind: "harness", provider: "acp", adapter: "agy", args: "acp", connectionDescription: "Harness · Agent app started over ACP. It brings its own tools and sign-in." },
  { id: "acp", label: "Local ACP Command", subtitle: "Any agent app started by a command", kind: "harness", provider: "acp", connectionDescription: "Harness · Agent app started over ACP. It brings its own tools and sign-in." },
  { id: "anthropic", label: "Anthropic API", subtitle: "API key", kind: "key", provider: "anthropic", connectionDescription: "Direct Connection · Kollab runs the model on its own engine." },
  { id: "openai", label: "OpenAI API", subtitle: "API key", kind: "key", provider: "openai", connectionDescription: "Direct Connection · Kollab runs the model on its own engine." },
  { id: "openai_responses", label: "ChatGPT", subtitle: "Sign in with your plan", kind: "signin", provider: "openai_responses", connectionDescription: "Direct Connection · Kollab uses the model through your ChatGPT plan." },
  { id: "openrouter", label: "OpenRouter", subtitle: "One key, many models", kind: "key", provider: "openrouter", connectionDescription: "Direct Connection · Kollab runs the model on its own engine." },
  { id: "gemini", label: "Gemini API", subtitle: "API key", kind: "key", provider: "gemini", connectionDescription: "Direct Connection · Kollab runs the model on its own engine." },
  { id: "azure", label: "Azure OpenAI", subtitle: "Your Azure deployment", kind: "key", provider: "azure_openai", connectionDescription: "Direct Connection · Kollab runs the model on its own engine." },
  { id: "custom", label: "Custom Endpoint", subtitle: "OpenAI or Anthropic format", kind: "custom", provider: "custom", connectionDescription: "Custom Endpoint · Any server that speaks the OpenAI or Anthropic API." },
];
// The setup panel owns the ChatGPT sign-in: its finish action stores the tokens and saves
// them under this profile name, the one token refresh looks up (#2651).
const CHATGPT_SETUP_PROVIDER = "OpenAI (sign in with ChatGPT)";
const CHATGPT_PROFILE = "openai-oauth";

export const DEFAULTS: Record<string, string> = {
  "claude-code": "Claude Code", codex: "Codex", opencode: "OpenCode", antigravity: "Antigravity CLI", acp: "Local ACP Command", anthropic: "Anthropic API",
  openai: "OpenAI API", openai_responses: "ChatGPT", openrouter: "OpenRouter", gemini: "Gemini API",
  azure: "Azure OpenAI", azure_openai: "Azure OpenAI", custom: "Local Models",
};
// OpenAI format API providers for the Add Provider search (#2344). Each base URL was read
// from the provider's own docs. Picking one fills a Custom Endpoint with it.
export const MORE_PROVIDERS: Array<{ label: string; baseUrl: string }> = [
  { label: "Cerebras", baseUrl: "https://api.cerebras.ai/v1" },
  { label: "DeepInfra", baseUrl: "https://api.deepinfra.com/v1/openai" },
  { label: "DeepSeek", baseUrl: "https://api.deepseek.com" },
  { label: "Fireworks AI", baseUrl: "https://api.fireworks.ai/inference/v1" },
  { label: "Groq", baseUrl: "https://api.groq.com/openai/v1" },
  { label: "Hugging Face", baseUrl: "https://router.huggingface.co/v1" },
  { label: "Mistral", baseUrl: "https://api.mistral.ai/openai/v1" },
  { label: "Moonshot (Kimi)", baseUrl: "https://api.moonshot.ai/v1" },
  { label: "Nebius Token Factory", baseUrl: "https://api.tokenfactory.nebius.com/v1" },
  { label: "Perplexity", baseUrl: "https://api.perplexity.ai" },
  { label: "Together AI", baseUrl: "https://api.together.ai/v1" },
  { label: "xAI", baseUrl: "https://api.x.ai/v1" },
  { label: "Z.ai", baseUrl: "https://api.z.ai/api/paas/v4" },
];
const HARNESS_CHOICES = [
  ...CHOICES.filter((item) => item.kind === "harness" && item.id !== "acp"),
  ...CHOICES.filter((item) => item.kind === "harness" && item.id === "acp"),
];
const errorText = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);
const CODE_NOT_COPIED = "Could not copy the code. Select it to copy it.";
/** Tile title with its mark on the left, centered on the title line. */
const tileContent = (markId: string | undefined, label: string, subtitle: string, glyph?: "acp" | "custom") => <><span className="flex items-center gap-2 text-sm font-medium">{glyph === "acp" ? <SquareTerminal aria-hidden="true" data-icon="SquareTerminal" className="size-4 shrink-0 text-muted-foreground" /> : glyph === "custom" ? <Server aria-hidden="true" data-icon="Server" className="size-4 shrink-0 text-muted-foreground" /> : <ProviderMark id={markId} />}{label}</span><span className="text-xs text-muted-foreground">{subtitle}</span></>;
const keyVariableFor = (value: string) => `KOLLAB_${value.trim().replace(/[^a-zA-Z0-9]/g, "_").toUpperCase()}_API_KEY`;

function parseArguments(value: string): string[] | null {
  const result: string[] = [];
  const characters = Array.from(value);
  let current = "";
  let quote: "'" | '"' | null = null;
  let escaped = false;
  let started = false;

  for (let index = 0; index < characters.length; index += 1) {
    const character = characters[index];
    if (escaped) {
      current += character;
      escaped = false;
      started = true;
    } else if (quote === "'") {
      if (character === "'") quote = null;
      else current += character;
      started = true;
    } else if (character === "\\") {
      const next = characters[index + 1];
      if (next && (/\s/.test(next) || next === "\\" || next === "'" || next === '"')) {
        escaped = true;
        started = true;
      } else {
        current += character;
        started = true;
      }
    } else if (quote) {
      if (character === quote) quote = null;
      else current += character;
      started = true;
    } else if (character === "'" || character === '"') {
      quote = character;
      started = true;
    } else if (/\s/.test(character)) {
      if (started) result.push(current);
      current = "";
      started = false;
    } else {
      current += character;
      started = true;
    }
  }

  if (quote) return null;
  if (started) result.push(current);
  return result;
}

export function AddProviderDialog({
  api, profiles, hasProfile = profiles.length > 0, open, onOpenChange, onSaved, initialStep = "provider", profile,
}: {
  api: EngineApi;
  /** The saved providers; a fresh install already lists the seeded `local` one. */
  profiles: Profile[];
  /** Whether a Profile exists. Without one, the provider saved here gets the first Profile, set as Default (#3352). */
  hasProfile?: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: () => void | Promise<void>;
  initialStep?: Step;
  profile?: Profile | null;
}) {
  const [step, setStep] = useState<Step>(initialStep);
  const [choiceId, setChoiceId] = useState<ProviderKind>("anthropic");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [readKeyFromEnv, setReadKeyFromEnv] = useState(false);
  const [command, setCommand] = useState("");
  const [args, setArgs] = useState("");
  const [replaceSavedCommand, setReplaceSavedCommand] = useState(false);
  const [connectionCheckPending, setConnectionCheckPending] = useState(false);
  const [environmentChanged, setEnvironmentChanged] = useState(false);
  const [environmentRemoved, setEnvironmentRemoved] = useState<string[]>([]);
  const [environmentRows, setEnvironmentRows] = useState<Array<{ name: string; value: string; saved?: boolean }>>([]);
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [modelSearch, setModelSearch] = useState("");
  const [discoveredModels, setDiscoveredModels] = useState<string[]>([]);
  const [hiddenModels, setHiddenModels] = useState<string[]>([]);
  const [apiFormat, setApiFormat] = useState<"openai" | "anthropic">("openai");
  const [moreSearch, setMoreSearch] = useState("");
  const [morePick, setMorePick] = useState("");
  const [flowId, setFlowId] = useState("");
  const [oauthContext, setOauthContext] = useState<Record<string, unknown>>({});
  const [copiedCode, setCopiedCode] = useState("");
  const [modelCount, setModelCount] = useState<number | null>(null);
  const [checkedConnection, setCheckedConnection] = useState(false);
  const [commandError, setCommandError] = useState("");
  const [installCommand, setInstallCommand] = useState("");
  const [installable, setInstallable] = useState("");
  const [showInstallCommand, setShowInstallCommand] = useState(false);
  const [harnessAvailability, setHarnessAvailability] = useState<Record<string, "available" | "missing" | "unknown">>({});
  const [installingHarness, setInstallingHarness] = useState("");
  const [harnessErrors, setHarnessErrors] = useState<Record<string, string>>({});
  const availabilityGeneration = useRef(0);
  const [availabilityRefresh, setAvailabilityRefresh] = useState(0);
  useEffect(() => {
    if (!open || step !== "provider" || typeof api.listAcpAvailability !== "function") return;
    const generation = ++availabilityGeneration.current;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;
    let pending = false;
    let unresolved = true;
    setHarnessAvailability({});
    const poll = async () => {
      if (controller.signal.aborted || document.hidden || pending || !unresolved || attempts >= 10) return;
      pending = true;
      attempts += 1;
      const request = new AbortController();
      const cancelRequest = () => request.abort();
      controller.signal.addEventListener("abort", cancelRequest, { once: true });
      const requestDeadline = setTimeout(cancelRequest, 5000);
      try {
        const result = await api.listAcpAvailability(request.signal);
        if (controller.signal.aborted || request.signal.aborted || availabilityGeneration.current !== generation) return;
        const harnesses = result.harnesses ?? {};
        setHarnessAvailability(harnesses);
        setHarnessErrors((previous) => {
          const next = { ...previous };
          for (const [adapter, availability] of Object.entries(harnesses)) {
            if (availability === "available") delete next[adapter];
          }
          return next;
        });
        unresolved = Object.keys(harnesses).length === 0 || Object.values(harnesses).some((value) => value === "unknown");
        if (unresolved && attempts < 10 && !document.hidden) timer = setTimeout(() => void poll(), 1000);
      } catch {
        if (!controller.signal.aborted && availabilityGeneration.current === generation) setHarnessAvailability({});
        unresolved = false;
      } finally {
        clearTimeout(requestDeadline);
        controller.signal.removeEventListener("abort", cancelRequest);
        pending = false;
      }
    };
    const visibilityChanged = () => {
      if (document.hidden) { if (timer) clearTimeout(timer); timer = undefined; }
      else void poll();
    };
    document.addEventListener("visibilitychange", visibilityChanged);
    void poll();
    return () => {
      availabilityGeneration.current += 1;
      controller.abort();
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibilityChanged);
    };
  }, [api, open, step, availabilityRefresh]);
  const installHarness = async (adapter: string) => {
    setInstallingHarness(adapter);
    setHarnessErrors((previous) => ({ ...previous, [adapter]: "" }));
    try {
      const result = await api.installAcpAdapter(adapter);
      if (!result.success) {
        setHarnessErrors((previous) => ({ ...previous, [adapter]: result.error === "install_timeout" ? "Installation took too long. Try again." : "Installation could not finish. Try again." }));
      } else {
        setAvailabilityRefresh((value) => value + 1);
      }
    } catch {
      setHarnessErrors((previous) => ({ ...previous, [adapter]: "Installation failed. Try again." }));
    } finally {
      setInstallingHarness((current) => current === adapter ? "" : current);
    }
  };
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [signInRetrying, setSignInRetrying] = useState(false);
  const [status, setStatus] = useState("");
  const checkRequestRef = useRef(0);
  const checkInFlightRef = useRef(false);
  const connectionResultRef = useRef<HTMLDivElement | null>(null);
  const commandInputRef = useRef<HTMLInputElement | null>(null);
  const modelInputRef = useRef<HTMLInputElement | null>(null);
  const moreRef = useRef<HTMLDivElement | null>(null);
  const choice = CHOICES.find((item) => item.id === choiceId) ?? CHOICES[3];
  const defaultModel = model.trim() || discoveredModels[0] || "";
  const keptHidden = hiddenModels.filter((item) => item !== defaultModel);
  const editing = Boolean(profile);
  const savedCommandIsRedacted = profile?.provider === "acp" && profile.acp_command?.includes(REDACTED_ACP_COMMAND);
  const preserveSavedCommand = choice.kind === "harness" && savedCommandIsRedacted && !replaceSavedCommand;
  const moreMatches = MORE_PROVIDERS.filter((item) => item.label.toLocaleLowerCase().includes(moreSearch.trim().toLocaleLowerCase()));
  // A tile click or new typing replaces a picked API provider, along with the address it filled in.
  const dropMorePick = () => {
    if (!morePick) return;
    setMorePick("");
    setBaseUrl("");
  };
  useEffect(() => {
    if (moreSearch.trim() && !morePick) moreRef.current?.scrollIntoView({ block: "nearest" });
  }, [moreSearch, morePick]);
  const pickMore = (item: (typeof MORE_PROVIDERS)[number]) => {
    setChoiceId("custom");
    setApiFormat("openai");
    setBaseUrl(item.baseUrl);
    setMorePick(item.label);
    setMoreSearch(item.label);
  };
  const duplicate = useMemo(() => profiles.some((item) =>
    item.name.trim().toLocaleLowerCase() === name.trim().toLocaleLowerCase() && item.name !== profile?.name,
  ), [profiles, name, profile?.name]);

  useEffect(() => {
    if (!open) return;
    const customAnthropic = profile?.provider === "anthropic" && !!profile.base_url && !isDefaultAnthropicBaseUrl(profile.base_url);
    const match = profile && (customAnthropic
      ? CHOICES.find((item) => item.id === "custom")
      : profile.provider === "acp"
        ? CHOICES.find((item) => item.adapter === profile.acp_adapter) ?? CHOICES.find((item) => item.id === "acp")
        : CHOICES.find((item) => item.provider === profile.provider));
    setChoiceId(match?.id ?? "anthropic");
    setName(profile?.name ?? "");
    setDescription(profile?.description ?? "");
    const commandIsRedacted = profile?.provider === "acp" && profile.acp_command?.includes(REDACTED_ACP_COMMAND);
    setCommand(commandIsRedacted ? "" : profile?.acp_command?.[0] ?? profile?.acp_adapter ?? "");
    setArgs(commandIsRedacted ? "" : profile?.acp_command?.slice(1).join(" ") ?? "");
    setReplaceSavedCommand(false);
    const wasChecking = checkInFlightRef.current;
    checkRequestRef.current += 1;
    checkInFlightRef.current = false;
    setConnectionCheckPending(false);
    if (wasChecking) setBusy(false);
    setEnvironmentChanged(false);
    setEnvironmentRemoved([]);
    setEnvironmentRows((profile?.env_keys ?? []).map((key) => ({ name: key, value: "", saved: true })));
    setApiKey("");
    setReadKeyFromEnv(Boolean(profile?.api_key_env));
    setBaseUrl(profile?.base_url ?? "");
    setModel(profile?.model ?? "");
    setDiscoveredModels([]);
    setModelSearch("");
    setHiddenModels(profile?.hidden_models ?? []);
    setApiFormat(profile?.provider === "anthropic" ? "anthropic" : "openai");
    setMoreSearch("");
    setMorePick("");
    setStep(initialStep);
    setFlowId("");
    setOauthContext({});
    setModelCount(null);
    setCheckedConnection(false);
    setCommandError("");
    setInstallCommand("");
    setHarnessErrors({});
    setError("");
    setSignInRetrying(false);
    setStatus("");
  }, [open, profile, initialStep]);

  useEffect(() => {
    if (!open || !flowId || oauthContext.oauth_status === "signed_in") return;
    let active = true;
    let timer: number;
    const poll = () => {
      timer = window.setTimeout(() => {
        void api.panelAction("", "setup", "oauth_poll", { flow_id: flowId }).then((result) => {
          if (!active) return;
          setSignInRetrying(false);
          if (!result.ok && !result.poll) {
            setFlowId("");
            setOauthContext({});
            setStatus("");
            setError(result.message || "Sign-in failed. Start again.");
            return;
          }
          const context = (result.panel?.context ?? {}) as Record<string, unknown>;
          setError("");
          setOauthContext(context);
          setStatus(String(context.oauth_message ?? context.oauth_status ?? "Waiting for sign-in"));
        }).catch((reason: unknown) => {
          if (!active) return;
          const ended = reason instanceof ApiError && reason.status >= 400 && reason.status < 500;
          setSignInRetrying(!ended);
          if (ended) {
            setError(errorText(reason));
            setFlowId("");
            setOauthContext({});
            setStatus("");
          } else poll();
        });
      }, 1500);
    };
    poll();
    return () => { active = false; window.clearTimeout(timer); };
  }, [api, flowId, oauthContext, open]);

  const userCode = String(oauthContext.user_code ?? "");
  const codeCopied = Boolean(userCode) && copiedCode === userCode;
  useEffect(() => {
    if (!copiedCode) return;
    const timer = window.setTimeout(() => setCopiedCode(""), 3000);
    return () => window.clearTimeout(timer);
  }, [copiedCode]);
  const copyUserCode = async () => {
    const copied = await copyText(navigator.clipboard, userCode);
    setCopiedCode(copied ? userCode : "");
    setError((current) => copied ? (current === CODE_NOT_COPIED ? "" : current) : CODE_NOT_COPIED);
  };

  useEffect(() => {
    if (status || error || signInRetrying || installCommand || modelCount !== null || connectionCheckPending) {
      connectionResultRef.current?.scrollIntoView({ block: "nearest" });
    }
  }, [status, error, signInRetrying, installCommand, modelCount, connectionCheckPending]);

  useEffect(() => {
    if (modelCount === 0 && (choice.kind === "key" || choice.kind === "custom")) {
      modelInputRef.current?.focus({ preventScroll: true });
    }
  }, [choice.kind, discoveredModels.length, modelCount]);

  const close = (next: boolean) => {
    if (!next) {
      checkRequestRef.current += 1;
      if (checkInFlightRef.current) {
        checkInFlightRef.current = false;
        setConnectionCheckPending(false);
        setBusy(false);
      }
      if (flowId) {
        void api.panelAction("", "setup", "oauth_cancel", { flow_id: flowId }).catch(() => {});
        setFlowId("");
      }
    }
    onOpenChange(next);
  };
  const startSignIn = async () => {
    setBusy(true); setError(""); setSignInRetrying(false);
    try {
      const result = await api.panelAction("", "setup", "oauth_start", {
        values: { provider: CHATGPT_SETUP_PROVIDER }, step: "oauth_sign_in",
      });
      const context = (result.panel?.context ?? {}) as Record<string, unknown>;
      setOauthContext(context);
      setFlowId(String(context.oauth_flow_id ?? ""));
      setStatus(String(context.oauth_message ?? context.oauth_status ?? "Waiting for sign-in"));
    } catch (reason) { setError(errorText(reason)); }
    finally { setBusy(false); }
  };

  const validateName = () => {
    if (!name.trim()) { setError("Enter a provider name."); return false; }
    if (duplicate) { setError("A provider with this name already exists."); return false; }
    setError("");
    return true;
  };
  const keyVariable = profile?.api_key_env || keyVariableFor(name || "provider");
  const save = async (): Promise<string | null> => {
    if (choice.kind !== "signin" && !validateName()) { setStep("name"); return null; }
    if (choice.kind === "custom" && !baseUrl.trim()) { setError("Enter a base URL."); return null; }
    if ((morePick || (choice.kind === "key" && (!editing || profile?.api_key_env) && !readKeyFromEnv)) && !apiKey.trim()) { setError("Enter an API key."); return null; }
    const executable = command.trim();
    if (choice.kind === "harness" && !preserveSavedCommand && !executable) { setError("Enter an ACP command."); return null; }
    const parsedArgs = parseArguments(args);
    if (parsedArgs === null) { setError("Close the quote in Arguments."); return null; }
    setBusy(true); setError("");
    try {
      const commandParts = [executable, ...parsedArgs];
      const environmentValues = Object.fromEntries(environmentRows.flatMap(({ name: key, value }) =>
        key.trim() && value ? [[key.trim(), value]] : [],
      ));
      const body: ProfileWrite & Record<string, unknown> = {
        name: name.trim(), provider: choice.provider,
        ...(description.trim() ? { description: description.trim() } : {}),
        ...((choice.kind === "key" || choice.kind === "custom") ? { model: model.trim() || discoveredModels[0] || "" } : {}),
        ...(choice.kind === "harness" && discoveredModels[0] ? { model: discoveredModels[0] } : {}),
        ...((choice.kind === "key" || choice.kind === "custom") && keptHidden.length ? { hidden_models: keptHidden } : {}),
        ...((choice.id === "anthropic" || choice.id === "azure") && baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
        ...(choice.kind === "harness" ? { command: commandParts, env: environmentValues } : {}),
        ...((choice.kind === "key" || choice.kind === "custom") && apiKey ? { api_key: apiKey } : {}),
        ...(choice.kind === "key" && readKeyFromEnv ? { api_key_env: keyVariable } : {}),
        ...(choice.kind === "custom" ? { provider: apiFormat === "anthropic" ? "anthropic" : "custom", base_url: baseUrl.trim() } : {}),
      };
      let saved = name.trim();
      if (profile) {
        const update: ProfileUpdate = {
          ...(name.trim() !== profile.name ? { new_name: name.trim() } : {}),
          ...(choice.kind !== "custom" && choice.provider !== profile.provider ? { provider: choice.provider } : {}),
          ...(description.trim() !== (profile.description ?? "") ? { description: description.trim() } : {}),
          ...(model.trim() && model.trim() !== profile.model ? { model: model.trim() } : {}),
          ...((choice.kind === "key" || choice.kind === "custom") && keptHidden.join("\n") !== (profile.hidden_models ?? []).join("\n") ? { hidden_models: keptHidden } : {}),
          ...(apiKey ? { api_key: apiKey } : {}),
          ...(choice.kind === "key" && (readKeyFromEnv || profile?.api_key_env) ? { api_key_env: readKeyFromEnv ? keyVariable : "" } : {}),
          ...(choice.kind === "custom" ? { base_url: baseUrl.trim(), provider: body.provider } : {}),
          ...((choice.id === "anthropic" || choice.id === "azure") && baseUrl.trim() ? { base_url: baseUrl.trim() } : {}),
          ...(choice.kind === "harness" && !preserveSavedCommand ? { command: commandParts } : {}),
          ...(choice.kind === "harness" && environmentChanged ? { env: environmentValues, env_remove: environmentRemoved } : {}),
        };
        await api.updateProfile(profile.name, update);
      } else if (choice.kind === "signin") {
        const finished = await api.panelAction("", "setup", "finish", {
          values: { provider: CHATGPT_SETUP_PROVIDER }, oauth_flow_id: flowId,
        });
        if (!finished.ok) { setError(finished.message || "ChatGPT could not be added."); return null; }
        saved = CHATGPT_PROFILE;
      } else {
        if ((choice.kind === "key" || choice.kind === "custom") && !String(body.model ?? "").trim()) {
          setError("Enter a model name, or check the connection to find models.");
          return null;
        }
        await api.createProfile(body);
      }
      setStatus("Provider saved");
      let models: Array<{ model: string }> = [];
      const createsFirstProfile = !profile && !hasProfile;
      const waitsForFirstHarnessProfile = createsFirstProfile && choice.kind === "harness";
      try {
        let discoveryMore = false;
        const catalogWaitDeadline = Date.now() + 10_000;
        let missingCheckedModels = false;
        let refresh = true;
        do {
          const choices = await api.listModelChoices("", refresh);
          refresh = false;
          models = choices.choices.filter((item) => item.profile === saved);
          discoveryMore = Boolean(choices.discovery?.[saved]?.more);
          missingCheckedModels = discoveredModels.some((discovered) =>
            !models.some((item) => item.model === discovered),
          );
          if (waitsForFirstHarnessProfile && (discoveryMore || missingCheckedModels)) {
            if (Date.now() >= catalogWaitDeadline) break;
            setStatus("Provider saved. Waiting for its model catalog...");
            await new Promise<void>((resolve) => window.setTimeout(resolve, 250));
          }
        } while (
          waitsForFirstHarnessProfile
          && (discoveryMore || missingCheckedModels)
        );
      } catch {
        setStatus("Provider saved. Model discovery is unavailable; using the selected model.");
      }
      setModelCount(models.length || discoveredModels.length);
      if (createsFirstProfile) {
        const firstModel = models.find((item) => item.model === String(body.model ?? ""))
          ?? models[0]
          ?? (!body.model ? undefined : { model: String(body.model) });
        if (firstModel?.model) {
          const defaultProfile = firstModel.model;
          let created: { name?: string } | null = null;
          try {
            created = await api.createLoadout({ name: defaultProfile, provider_profile: saved, model: firstModel.model });
          } catch (reason) {
            setStatus(`Provider saved. The first Profile could not be created: ${errorText(reason)}`);
          }
          if (created) {
            try {
              await api.putJobs({ default: { use: created.name ?? defaultProfile } });
            } catch (reason) {
              setStatus(`Profile ${created.name ?? defaultProfile} was created but could not be set as Default: ${errorText(reason)}`);
            }
          }
        } else {
          setStatus("Provider saved. Kollab did not report a model, so no Profile was created.");
        }
      }
      await onSaved();
      close(false);
      return saved;
    } catch (reason) { setError(errorText(reason)); return null; }
    finally { setBusy(false); }
  };

  // Connection evidence belongs to the exact launch settings that were checked.
  // Editing those fields invalidates the old verdict and any adapter-install hint.
  const clearHarnessCheck = () => {
    setCheckedConnection(false);
    setStatus("");
    setError("");
    setCommandError("");
    setInstallCommand("");
    setInstallable("");
    setDiscoveredModels([]);
    setModelCount(null);
  };

  const checkConnection = async () => {
    if (checkInFlightRef.current) return;
    const executable = command.trim();
    if (choice.kind === "harness" && !preserveSavedCommand && !executable) {
      setCommandError("Enter an ACP command.");
      commandInputRef.current?.focus();
      return;
    }
    const parsedArgs = parseArguments(args);
    if (parsedArgs === null) {
      setError("Close the quote in Arguments.");
      return;
    }
    checkInFlightRef.current = true;
    const request = ++checkRequestRef.current;
    setConnectionCheckPending(true);
    setBusy(true);
    setCheckedConnection(false);
    setCommandError("");
    setInstallCommand("");
    setInstallable("");
    setError("");
    setStatus("");
    try {
      const commandParts = preserveSavedCommand ? profile?.acp_command ?? [] : [executable, ...parsedArgs];
      const environmentValues = Object.fromEntries(environmentRows.flatMap(({ name: key, value }) =>
        key.trim() && value ? [[key.trim(), value]] : [],
      ));
      const checkBody: ProfileWrite = {
        name: name.trim(),
        ...(profile ? { profile_name: profile.name } : {}),
        provider: choice.kind === "custom" ? (apiFormat === "anthropic" ? "anthropic" : "custom") : choice.provider,
        ...((choice.kind === "key" || choice.kind === "custom") && apiKey ? { api_key: apiKey } : {}),
        ...(choice.kind === "key" && readKeyFromEnv ? { api_key_env: keyVariable } : {}),
        ...(choice.kind === "custom" || choice.id === "anthropic" || choice.id === "azure" ? { base_url: baseUrl.trim() } : {}),
        ...(choice.kind === "harness" ? { command: commandParts, env: environmentValues } : {}),
      };
      const result = await api.checkProvider(checkBody);
      if (checkRequestRef.current !== request) return;
      setInstallCommand(result.install_command ?? "");
      setInstallable(result.installable ?? "");
      const models = result.models ?? [];
      setDiscoveredModels(models);
      setModelCount(choice.kind === "harness" ? null : models.length);
      setCheckedConnection(result.success);
      setStatus(result.success ? result.message || "Connection succeeded." : "");
      if (!result.success) setError(result.message || result.error || "Connection failed.");
      else if (choice.kind !== "harness" && !model.trim() && models[0]) setModel(models[0]);
    } catch (reason) {
      if (checkRequestRef.current === request) setError(errorText(reason));
    } finally {
      if (checkRequestRef.current === request) {
        checkInFlightRef.current = false;
        setConnectionCheckPending(false);
        setBusy(false);
      }
    }
  };

  return <Dialog open={open} onOpenChange={close}>
    <DialogContent data-step={step} className="data-[step=connect]:h-[760px] flex h-[640px] max-h-[min(85vh,calc(100dvh-2*var(--safe-top)))] w-[min(760px,var(--dialog-room))] flex-col gap-0 overflow-hidden p-0 sm:max-w-[760px]">
      <DialogHeader className="shrink-0 px-6 pt-6 pb-3 text-left">
        <DialogTitle>{editing ? "Edit Provider" : "Add Provider"}</DialogTitle>
        <DialogDescription className="sr-only">Choose a provider, name it when available, and connect.</DialogDescription>
        <ol aria-label="Add Provider steps" className="flex gap-6 pt-2 text-xs text-muted-foreground">
          {(choice.kind === "signin" ? ["provider", "connect"] as const : ["provider", "name", "connect"] as const).map((item, index) => {
            const complete = step === "connect" || (step === "name" && item === "provider");
            return <li key={item} data-step-complete={complete || undefined} aria-current={step === item ? "step" : undefined} className={`flex items-center gap-1 ${step === item ? "border-b-2 border-highlight pb-2 font-semibold text-foreground" : "pb-2"}`}>{complete ? <TickCircleFilled aria-hidden="true" className="size-3 text-highlight" /> : `${index + 1} `}{item[0].toUpperCase() + item.slice(1)}</li>;
          })}
        </ol>
        {step === "connect" ? <div className="pt-3"><h3 className="truncate font-semibold">{name || choice.label}</h3><p className="text-xs text-muted-foreground">{choice.connectionDescription}</p></div> : null}
      </DialogHeader>
      <div data-dialog-scroll-viewport className="min-h-0 flex-1 overflow-y-auto px-6 py-3">
        {step === "provider" ? <div className="space-y-5">
          <section><h3 className="text-sm font-semibold">Harnesses</h3><p className="text-muted-foreground mt-1 text-xs">An agent app you already use. Kollab starts it and talks to it over ACP; it keeps its own tools and sign-in.</p><div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">{HARNESS_CHOICES.map((item) => {
            const adapter = item.id === "codex" ? "codex-cli" : item.id;
            const missing = ["claude-code", "codex-cli", "opencode"].includes(adapter) && harnessAvailability[adapter] === "missing";
            return <div key={item.id} className="relative min-w-0">
              <button type="button" aria-pressed={choiceId === item.id} onClick={() => { if (item.id === choiceId) return; dropMorePick(); setMoreSearch(""); setChoiceId(item.id); setCommand(item.adapter ?? ""); setArgs(item.args ?? ""); setReplaceSavedCommand(true); clearHarnessCheck(); }} className={`relative h-full w-full rounded-lg p-3 text-left transition-colors ${missing ? "pr-24" : "pr-9"} ${choiceId === item.id ? "bg-muted" : "bg-muted/50 hover:bg-muted"}`}>
                {tileContent(item.id, item.label, item.subtitle, item.id === "acp" ? "acp" : undefined)}
                {choiceId === item.id ? <TickCircleFilled aria-hidden="true" className={`absolute right-3 size-4 text-highlight ${missing ? "bottom-3" : "top-3"}`} /> : null}
              </button>
              {missing ? <Button type="button" size="sm" variant="secondary" aria-label={installingHarness === adapter ? `Installing ${item.label}` : `Install ${item.label}`} aria-busy={installingHarness === adapter || undefined} className="absolute top-2 right-2 pointer-coarse:min-h-11" disabled={Boolean(installingHarness)} onClick={() => void installHarness(adapter)}>{installingHarness === adapter ? "Installing…" : "Install"}</Button> : null}
              {harnessErrors[adapter] ? <p role="alert" className="px-3 pt-1 text-xs text-destructive">{harnessErrors[adapter]}</p> : null}
            </div>;
          })}</div></section>
          <section><h3 className="text-sm font-semibold">Direct Connections</h3><p className="text-muted-foreground mt-1 text-xs">Kollab runs the model itself on its own engine, with its own tools, hooks and agents.</p><div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">{CHOICES.filter((item) => item.kind !== "harness").map((item) => <button type="button" key={item.id} aria-pressed={choiceId === item.id && !morePick} onClick={() => { dropMorePick(); setMoreSearch(""); setChoiceId(item.id); }} className={`relative rounded-lg p-3 pr-9 text-left transition-colors ${choiceId === item.id && !morePick ? "bg-muted" : "bg-muted/50 hover:bg-muted"}`}>{tileContent(item.id, item.label, item.subtitle, item.id === "custom" ? "custom" : undefined)}{choiceId === item.id && !morePick ? <TickCircleFilled aria-hidden="true" className="absolute top-3 right-3 size-4 text-highlight" /> : null}</button>)}</div><div ref={moreRef} className="mt-2 space-y-1"><div className="relative"><Input aria-label="More API providers" className="pr-9 pointer-coarse:min-h-11" placeholder="More API providers: Groq, DeepSeek, Mistral, xAI, Together..." value={moreSearch} onChange={(event) => { dropMorePick(); setMoreSearch(event.target.value); }} />{morePick ? <TickCircleFilled aria-hidden="true" className="absolute top-1/2 right-3 size-4 -translate-y-1/2 text-highlight" /> : null}</div>{moreSearch.trim() && !morePick ? (moreMatches.length ? <div className="flex flex-col gap-1">{moreMatches.map((item) => <button type="button" key={item.label} onClick={() => pickMore(item)} className="flex w-full min-w-0 items-center justify-between gap-3 rounded-lg bg-muted/50 px-3 py-2 text-left transition-colors hover:bg-muted pointer-coarse:min-h-11"><span className="shrink-0 text-sm font-medium">{item.label}</span><span className="min-w-0 truncate font-mono text-xs text-muted-foreground">{new URL(item.baseUrl).host}</span></button>)}</div> : <p className="px-1 text-xs text-muted-foreground">No provider matches. Custom Endpoint takes any other OpenAI format API.</p>) : null}</div></section>
        </div> : null}
        {step === "name" ? <div className="w-full max-w-[520px] space-y-3"><div className="mb-3 flex w-full items-center justify-between gap-3 rounded-lg bg-muted/50 p-3 text-sm"><div className="flex min-w-0 flex-col"><span className="font-medium">{morePick || choice.label}</span><span className="text-muted-foreground">{morePick ? "Custom Endpoint" : choice.kind === "harness" ? "Harness" : "Direct Connection"}</span></div><Button type="button" className="shrink-0 pointer-coarse:min-h-11 pointer-coarse:min-w-11" size="xs" variant="ghost" disabled={busy} onClick={() => setStep("provider")}>{choice.kind === "harness" ? "Change Harness" : "Change Provider"}</Button></div><div className="w-full max-w-[520px] space-y-1"><Label htmlFor="provider-name">Name</Label><Input id="provider-name" aria-label="Name" className="pointer-coarse:min-h-11" value={name} onChange={(event) => setName(event.target.value)} autoComplete="off" /><p className="text-xs text-muted-foreground">Shown in the provider list and every model picker.</p></div><div className="w-full space-y-1"><Label htmlFor="provider-id">ID</Label><Input id="provider-id" aria-label="ID" className="font-mono text-muted-foreground" value={name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")} readOnly /><p className="text-xs text-muted-foreground">Made from the name. Config files and the terminal use it.</p></div><div className="w-full space-y-1"><Label htmlFor="provider-description">Description</Label><Input id="provider-description" aria-label="Description" className="pointer-coarse:min-h-11" placeholder="Optional" value={description} onChange={(event) => setDescription(event.target.value)} /></div></div> : null}
        {step === "connect" ? <fieldset disabled={busy} className="m-0 w-full min-w-0 space-y-4 border-0 p-0">
          {choice.kind === "harness" ? <>
            {preserveSavedCommand ? <div className="space-y-2 rounded-lg bg-muted/50 p-3 text-sm">
              <p className="text-muted-foreground">The saved command and arguments are hidden by the engine. Leave them unchanged to keep the saved configuration.</p>
              <p className="text-xs text-muted-foreground">Recognized adapter: <code className="font-mono">{profile?.acp_adapter ?? "ACP adapter configured"}</code></p>
              <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => { setReplaceSavedCommand(true); setCommand(""); setArgs(""); clearHarnessCheck(); }}>Replace command and arguments</Button>
            </div> : <div className="grid gap-3 sm:grid-cols-2"><div className="space-y-1"><Label htmlFor="provider-command">Command</Label><Input ref={commandInputRef} id="provider-command" aria-label="Command" aria-invalid={Boolean(commandError)} disabled={busy} className="pointer-coarse:min-h-11" value={command} onChange={(event) => { setCommand(event.target.value); clearHarnessCheck(); }} />{commandError ? <p role="alert" className="text-sm text-destructive">{commandError}</p> : null}</div><div className="space-y-1"><Label htmlFor="provider-arguments">Arguments</Label><Input id="provider-arguments" aria-label="Arguments" disabled={busy} className="pointer-coarse:min-h-11" value={args} onChange={(event) => { setArgs(event.target.value); clearHarnessCheck(); }} placeholder="None" /></div></div>}
            <div className="w-full space-y-2"><Label>Environment Variables</Label>{environmentRows.map((row, index) => <div key={`${row.name}-${index}`} data-environment-row className="grid w-full grid-cols-1 items-start gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">{row.saved ? <><span data-environment-name className="min-w-0 break-all text-sm [overflow-wrap:anywhere] select-text">{row.name}</span><input type="hidden" aria-label={`Environment name ${index + 1}`} value={row.name} readOnly /></> : <Input aria-label={`Environment name ${index + 1}`} disabled={busy} className="pointer-coarse:min-h-11" value={row.name} placeholder="Name" onChange={(event) => { setEnvironmentChanged(true); setEnvironmentRows((rows) => rows.map((item, rowIndex) => rowIndex === index ? { ...item, name: event.target.value } : item)); clearHarnessCheck(); }} />}<div className="flex min-w-0 items-center gap-2 sm:contents"><Input aria-label={`Environment value ${index + 1}`} disabled={busy} className="min-w-0 flex-1 pointer-coarse:min-h-11" type="password" autoComplete="new-password" value={row.value} placeholder={row.saved ? "••••••••" : "Value"} onChange={(event) => { setEnvironmentChanged(true); setEnvironmentRows((rows) => rows.map((item, rowIndex) => rowIndex === index ? { ...item, value: event.target.value } : item)); clearHarnessCheck(); }} /><Button type="button" variant="ghost" size="sm" aria-label={`Remove environment variable ${index + 1}`} disabled={busy} onClick={() => { setEnvironmentChanged(true); if (row.saved) setEnvironmentRemoved((removed) => [...removed, row.name]); setEnvironmentRows((rows) => rows.filter((_, rowIndex) => rowIndex !== index)); clearHarnessCheck(); }}>Remove</Button></div></div>)}<Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => { setEnvironmentChanged(true); setEnvironmentRows((rows) => [...rows, { name: "", value: "" }]); clearHarnessCheck(); }}>Add Variable</Button><p className="text-xs text-muted-foreground">Leave blank to keep the saved values. Values stay on this computer and are never shown again after saving.</p></div>
          </> : choice.kind === "signin" ? <div className="max-w-[520px] rounded-lg bg-muted/50 p-4"><p className="mb-3 text-sm">Sign in with the ChatGPT account whose plan you want Kollab to use. A browser tab opens; come back here when it says you are done.</p><Button className="pointer-coarse:min-h-11" onClick={() => void startSignIn()} disabled={busy || Boolean(flowId)}>{flowId ? (oauthContext.oauth_status === "signed_in" ? "Signed In" : "Waiting for Sign-In") : "Sign In With ChatGPT"}</Button>{userCode ? <div className="mt-2 flex items-center gap-1"><code className="font-mono text-sm">{userCode}</code><TooltipIconButton type="button" tooltip={codeCopied ? "Copied" : "Copy Code"} className={codeCopied ? "text-highlight hover:text-highlight" : "text-muted-foreground hover:text-foreground"} onClick={() => void copyUserCode()}>{codeCopied ? <TickCircleFilled aria-hidden="true" /> : <CopyFilled aria-hidden="true" />}</TooltipIconButton></div> : null}{status ? <p role="status" className="mt-2 text-sm text-muted-foreground">{status}</p> : null}{typeof oauthContext.verification_url === "string" ? <a className="block text-sm underline" href={oauthContext.verification_url} target="_blank" rel="noreferrer">Open Sign-In Page</a> : null}</div> : <>
          {choice.kind === "custom" ? <div className="w-full space-y-1"><Label>API Format</Label><div role="group" aria-label="API Format" className="flex gap-4">{(["openai", "anthropic"] as const).map((format) => <button type="button" aria-pressed={apiFormat === format} key={format} onClick={() => setApiFormat(format)} className={`min-h-11 px-2 text-sm pointer-coarse:min-w-11 ${apiFormat === format ? "border-b-2 border-highlight" : "text-muted-foreground"}`}>{format === "openai" ? "OpenAI Format" : "Anthropic Format"}</button>)}</div><p className="text-xs text-muted-foreground">{apiFormat === "openai" ? "OpenAI Format covers LM Studio, Ollama, vLLM and most local servers." : "Anthropic Format works with Anthropic-compatible APIs."}</p></div> : null}
            {choice.kind === "custom" ? <>
              <div className="w-full max-w-[520px] space-y-1"><Label htmlFor="provider-base-url">Base URL</Label><Input id="provider-base-url" aria-label="Base URL" className="pointer-coarse:min-h-11" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder="https://..." /></div>
              <div className="w-full max-w-[520px] space-y-1"><Label htmlFor="provider-api-key">{morePick ? "API Key" : "API Key (Optional)"}</Label><Input id="provider-api-key" aria-label="API Key" className="pointer-coarse:min-h-11" type="password" autoComplete="new-password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder={editing ? "Leave blank to keep the saved key" : morePick ? "" : "Optional"} /></div>
            </> : <>
              <div className="w-full max-w-[520px] space-y-1"><Label htmlFor="provider-api-key">API Key</Label><Input id="provider-api-key" aria-label="API Key" className="pointer-coarse:min-h-11" type="password" autoComplete="new-password" disabled={readKeyFromEnv} value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder={readKeyFromEnv ? "" : editing ? "Leave blank to keep the saved key" : ""} /></div>
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-highlight dark:[color-scheme:dark]" checked={readKeyFromEnv} onChange={(event) => { const enabled = event.target.checked; setReadKeyFromEnv(enabled); if (enabled) setApiKey(""); }} /><span>Read the key from <code className="font-mono">{keyVariable}</code> instead</span></label>
              {choice.id === "azure" || choice.id === "anthropic" ? <div className="w-full max-w-[520px] space-y-1"><Label htmlFor="provider-base-url">Server Address</Label><Input id="provider-base-url" aria-label="Server Address" className="pointer-coarse:min-h-11" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder={choice.id === "anthropic" ? "Default (api.anthropic.com)" : "https://..."} /></div> : null}
            </>}
          </>}
          <div ref={connectionResultRef} data-recovery-group className="space-y-3">
            {connectionCheckPending ? <p role="status" aria-live="polite" className="text-sm text-muted-foreground">Checking connection…</p> : null}
            {modelCount !== null && !error ? <p role="status" className="flex items-center gap-1 text-sm text-highlight"><TickCircleFilled aria-hidden="true" className="size-4" />Connected · {modelCount} model{modelCount === 1 ? "" : "s"} found</p> : null}
            {status && modelCount === null && choice.kind !== "signin" ? <p role="status" className="text-sm text-muted-foreground">{status}</p> : null}
            {signInRetrying && flowId && choice.kind === "signin" ? <p role="status" className="text-sm text-muted-foreground">Connection interrupted. Retrying…</p> : null}
            {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
            {installable ? <AdapterInstall api={api} adapter={installable} disabled={busy} onInstalled={checkConnection}>
              {installCommand ? <div className="space-y-2"><button type="button" aria-expanded={showInstallCommand} className="text-xs text-muted-foreground underline" onClick={() => setShowInstallCommand((shown) => !shown)}>Show Command</button>{showInstallCommand ? <div className="flex min-w-0 items-start gap-2"><code className="min-w-0 flex-1 break-all font-mono text-xs">{installCommand}</code><Button type="button" variant="secondary" className="pointer-coarse:min-h-11" onClick={() => { void navigator.clipboard.writeText(installCommand).catch((reason: unknown) => setError(errorText(reason))); }}>Copy</Button></div> : null}</div> : null}
            </AdapterInstall> : installCommand ? <div aria-label="Install Command" className="space-y-2 rounded-lg bg-muted/50 p-3"><h3 className="text-sm font-semibold">Install Command</h3><p className="text-xs text-muted-foreground">Shown when the command is not found on this computer.</p><div className="flex min-w-0 items-start gap-2"><code className="min-w-0 flex-1 break-all font-mono text-xs">{installCommand}</code><Button type="button" variant="secondary" className="pointer-coarse:min-h-11" onClick={() => { void navigator.clipboard.writeText(installCommand).catch((reason: unknown) => setError(errorText(reason))); }}>Copy</Button></div></div> : null}
            {(choice.kind === "key" || choice.kind === "custom") && (editing || (modelCount !== null && discoveredModels.length === 0)) ? <div className="w-full max-w-[520px] space-y-1"><Label htmlFor="provider-model">Model</Label><Input ref={modelInputRef} id="provider-model" aria-label="Model" className="pointer-coarse:min-h-11" value={model} onChange={(event) => setModel(event.target.value)} placeholder="Model name" />{checkedConnection && discoveredModels.length === 0 ? <p className="text-muted-foreground text-xs">No models found. Enter a model name to continue.</p> : error ? <p className="text-muted-foreground text-xs">Enter a model name to continue.</p> : null}</div> : null}
          </div>
          {discoveredModels.length ? <div className="space-y-2" aria-label="Discovered Models">
            <ModelVisibilityList models={discoveredModels} hidden={hiddenModels} defaultModel={defaultModel} search={modelSearch} onSearch={setModelSearch} onHiddenChange={setHiddenModels} className="bg-background/60" rowClassName="min-h-8 pointer-coarse:min-h-11" />
          </div> : null}
        </fieldset> : null}
        {error && step !== "connect" ? <p role="alert" className="mt-3 text-sm text-destructive">{error}</p> : null}
      </div>
      <DialogFooter className="shrink-0 flex-col-reverse items-stretch justify-between gap-2 border-t bg-muted/30 px-6 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex gap-2">
          {step !== "provider" || editing ? <Button type="button" variant="ghost" className="pointer-coarse:min-h-11" disabled={busy} onClick={() => setStep(step === "connect" ? (choice.kind === "signin" ? "provider" : "name") : step === "provider" ? (choice.kind === "signin" ? "connect" : "name") : "provider")}>Back</Button> : null}
          {step === "provider" || editing ? <Button type="button" variant="ghost" className="pointer-coarse:min-h-11" disabled={busy && !connectionCheckPending} onClick={() => close(false)}>Cancel</Button> : null}
        </div>
        <div className="flex flex-col gap-2 sm:flex-row">{step === "connect" && choice.kind !== "signin" ? <Button type="button" variant="secondary" className="w-full pointer-coarse:min-h-11 sm:w-auto" disabled={busy || (!profile && !apiKey && !readKeyFromEnv && choice.kind !== "harness" && choice.kind !== "custom")} onClick={() => void checkConnection()}>{connectionCheckPending ? "Checking Connection…" : "Check Connection"}</Button> : null}
          {step !== "connect" ? <Button type="button" className="w-full pointer-coarse:min-h-11 sm:w-auto" disabled={busy} onClick={() => { if (step === "provider") { setName(profile?.name ?? (morePick || DEFAULTS[choice.id])); setStep(choice.kind === "signin" ? "connect" : "name"); setError(""); } else if (validateName()) setStep("connect"); }}>Next</Button> : <Button type="button" className="w-full pointer-coarse:min-h-11 sm:w-auto" disabled={busy || Boolean(flowId && choice.kind === "signin" && oauthContext.oauth_status !== "signed_in") || Boolean(!profile && (choice.kind === "key" || choice.kind === "custom") && modelCount !== null && discoveredModels.length === 0 && !model.trim())} onClick={() => void save()}>{busy ? "Saving…" : editing ? "Save Provider" : "Add Provider"}</Button>}</div>
      </DialogFooter>
    </DialogContent>
  </Dialog>;
}
