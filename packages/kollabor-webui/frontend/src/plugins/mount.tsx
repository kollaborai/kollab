/**
 * Where plugin UI mounts: block surfaces use `<div data-plugin="<id>">`; inline message tags use a scoped
 * `<span>`. Plugin CSS scopes to either mount and touch controls stay at least 44 px tall. An error boundary
 * keeps a plugin that throws while drawing from breaking the rest of the app.
 */
import {
  Component,
  Suspense,
  createContext,
  useEffect,
  useContext,
  useState,
  type ComponentType,
  type ElementType,
  type ErrorInfo,
  type ReactNode,
} from "react";
import { BoxFilled, ChartFilled, ComponentFilled, ElectricityFilled, Element4Filled, FlashFilled, GhostFilled, Hierarchy2Filled, Like1Filled, LinkCircleFilled, NotificationFilled, TaskSquareFilled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PluginPortalScopeContext } from "@/components/ui/plugin-portal-scope";
import { cn } from "@/lib/utils";
import type { PluginRecord } from "./registry";
import type { PluginSession, PluginTab } from "./sdk";
import { describePluginError, logPluginFailure, pluginRenderFailureMessage } from "./plugin-errors";

// ponytail: a short list of icon names a manifest's `icon` can use (the names plugins already write), each
// drawn with its filled icon. Add names here as plugins need them.
const ICONS: Readonly<Record<string, ElementType<{ className?: string }>>> = {
  bell: NotificationFilled,
  bot: GhostFilled,
  box: BoxFilled,
  "chart-column": ChartFilled,
  "git-branch": Hierarchy2Filled,
  "git-pull-request": LinkCircleFilled,
  hand: Like1Filled,
  "layout-dashboard": Element4Filled,
  "list-checks": TaskSquareFilled,
  plug: ElectricityFilled,
  puzzle: ComponentFilled,
  rocket: FlashFilled,
};

/** The icon for a manifest icon name (a puzzle piece for an unknown one), or a component a plugin passed. */
export function pluginIcon(icon: unknown): ElementType<{ className?: string }> {
  if (typeof icon === "function") return icon as ComponentType<{ className?: string }>;
  if (
    typeof icon === "object" &&
    icon !== null &&
    "$$typeof" in icon &&
    (icon.$$typeof === Symbol.for("react.memo") || icon.$$typeof === Symbol.for("react.forward_ref"))
  ) {
    return icon as ElementType<{ className?: string }>;
  }
  return (typeof icon === "string" && ICONS[icon]) || ComponentFilled;
}

/** Kollab's own panel for a plugin that failed: Retry, and its error text a click away. */
export function PluginFailure({
  title,
  error,
  onRetry,
  initiallyOpen = false,
  inset = true,
  inline = false,
}: {
  title?: string;
  error: string;
  onRetry: () => void;
  initiallyOpen?: boolean;
  /** Its own padding; off inside a dialog, which pads its body already. */
  inset?: boolean;
  /** Phrasing content for an inline message tag. */
  inline?: boolean;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const Root = inline ? "span" : "div";
  const Heading = inline ? "span" : "p";
  const Actions = inline ? "span" : "div";
  return (
    <Root
      role="alert"
      className={cn(
        inline ? "inline-flex min-w-0 items-baseline gap-1 text-sm" : "flex min-w-0 flex-col gap-3 text-sm",
        !inline && inset && "px-4 py-4 sm:px-6",
      )}
    >
      {title ? <Heading className="font-medium break-words">{title}</Heading> : null}
      <Actions className={inline ? "inline-flex flex-wrap gap-2" : "flex flex-wrap gap-2"}>
        <Button type="button" variant="outline" size="sm" className="pointer-coarse:min-h-11" onClick={onRetry}>
          Retry
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="pointer-coarse:min-h-11"
          aria-expanded={open}
          onClick={() => setOpen((shown) => !shown)}
        >
          View Error
        </Button>
      </Actions>
      {open ? (
        inline ? (
          <code className="text-muted-foreground break-all whitespace-pre-wrap">{error || "No error text was given."}</code>
        ) : (
          <pre className="bg-muted/40 text-muted-foreground max-h-60 overflow-auto rounded-md p-3 text-xs break-words whitespace-pre-wrap">
            {error || "No error text was given."}
          </pre>
        )
      ) : null}
    </Root>
  );
}

export const PLUGIN_RENDER_TIMEOUT_MS = 5_000;

function PluginSuspenseFallback({
  inline,
  onTimeout,
}: {
  inline: boolean;
  onTimeout: () => void;
}) {
  useEffect(() => {
    const timer = setTimeout(onTimeout, PLUGIN_RENDER_TIMEOUT_MS);
    return () => clearTimeout(timer);
  }, [onTimeout]);
  const Root = inline ? "span" : "div";
  return <Root role="status" className="text-muted-foreground text-sm">Rendering plugin view…</Root>;
}

type PluginBoundaryProps = {
  name: string;
  renderer?: string;
  resetKey?: unknown;
  inline?: boolean;
  errorFallback?: ReactNode;
  children: ReactNode;
};

const PluginRendererSurfaceContext = createContext<string | undefined>(undefined);

export function PluginRendererSurface({ renderer, children }: { renderer: string; children: ReactNode }) {
  return (
    <PluginRendererSurfaceContext.Provider value={renderer}>
      {children}
    </PluginRendererSurfaceContext.Provider>
  );
}

type PluginBoundaryState = { error: Error | null; timedOutSuspense?: boolean };

export class PluginBoundary extends Component<PluginBoundaryProps, PluginBoundaryState> {
  state: PluginBoundaryState = { error: null };

  static getDerivedStateFromError(error: unknown): { error: Error } {
    return { error: new Error(describePluginError(error)) };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    logPluginFailure(this.props.name, "failed to render", error, info.componentStack);
  }

  componentDidUpdate(previousProps: Readonly<PluginBoundaryProps>) {
    if (previousProps.resetKey !== this.props.resetKey && this.state.error) {
      this.setState(this.state.timedOutSuspense
        ? { error: null, timedOutSuspense: false }
        : { error: null });
    }
  }

  retry = () => this.setState(
    this.state.timedOutSuspense ? { error: null, timedOutSuspense: false } : { error: null },
  );

  failSuspendedRender = () => {
    const error = new Error("Plugin rendering remained suspended past its limit.");
    logPluginFailure(this.props.name, "render timed out", error);
    this.setState({ error, timedOutSuspense: true });
  };

  render() {
    if (!this.state.error) {
      return (
        <Suspense
          fallback={
            <PluginSuspenseFallback
              inline={Boolean(this.props.inline)}
              onTimeout={this.failSuspendedRender}
            />
          }
        >
          {this.props.children}
        </Suspense>
      );
    }
    if (this.props.errorFallback !== undefined) return this.props.errorFallback;
    return (
      <PluginFailure
        title={`${this.props.name} Failed to Render`}
        error={pluginRenderFailureMessage(this.props.renderer ?? "default")}
        onRetry={this.retry}
        inline={this.props.inline}
      />
    );
  }
}

/** Stable React identity for one plugin's renderer boundary. */
export function pluginRendererBoundaryKey(ownerPluginId: string, renderer: string): string {
  return JSON.stringify([ownerPluginId, renderer]);
}

/** Every plugin view, page tab and modal tab mounts through this. */
export function PluginMount({
  record,
  renderer = "default",
  resetKey,
  inline = false,
  errorFallback,
  children,
}: {
  record: Pick<PluginRecord, "id" | "name">;
  renderer?: string;
  resetKey?: unknown;
  inline?: boolean;
  errorFallback?: ReactNode;
  children: ReactNode;
}) {
  const inheritedRenderer = useContext(PluginRendererSurfaceContext);
  const activeRenderer = renderer === "default" ? inheritedRenderer ?? renderer : renderer;
  const [portalContainer, setPortalContainer] = useState<HTMLElement | null>(null);
  const Root = inline ? "span" : "div";
  const PortalRoot = inline ? "span" : "div";
  return (
    <Root
      data-plugin={record.id}
      className={inline ? "inline-flex min-w-0 align-baseline" : "flex min-h-0 min-w-0 flex-1 flex-col"}
    >
      <PluginPortalScopeContext.Provider value={{ scoped: true, container: portalContainer }}>
        <PluginBoundary
          key={pluginRendererBoundaryKey(record.id, activeRenderer)}
          name={record.name}
          renderer={activeRenderer}
          resetKey={resetKey}
          inline={inline}
          errorFallback={errorFallback}
        >
          {children}
        </PluginBoundary>
        <PortalRoot ref={setPortalContainer} data-plugin-portal-root="" className="contents" />
      </PluginPortalScopeContext.Provider>
    </Root>
  );
}

/** A plugin page's or modal's tab bar (it scrolls sideways on a phone) and the open tab. */
export function PluginTabs({
  record,
  tabs,
  session,
  rendererPrefix = "page-tab",
  surfaceId,
}: {
  record: PluginRecord;
  tabs: readonly PluginTab[];
  session?: PluginSession;
  rendererPrefix?: "page-tab" | "modal-tab";
  surfaceId?: string;
}) {
  const [active, setActive] = useState(tabs[0]?.id ?? "");
  const shown = tabs.some((tab) => tab.id === active) ? active : (tabs[0]?.id ?? "");
  return (
    <Tabs value={shown} onValueChange={setActive} className="min-h-0 flex-1 gap-0">
      <TabsList className="w-full shrink-0 justify-start overflow-x-auto px-2 sm:px-4">
        {tabs.map((tab) => (
          <TabsTrigger key={tab.id} value={tab.id} className="flex-none pointer-coarse:min-h-11">
            {tab.label}
          </TabsTrigger>
        ))}
      </TabsList>
      {tabs.map((tab) => (
        <TabsContent key={tab.id} value={tab.id} className="flex min-h-0 flex-col overflow-y-auto px-4 py-3 sm:px-6">
          <PluginMount
            record={record}
            renderer={`${rendererPrefix}:${encodeURIComponent(surfaceId ?? "")}:${encodeURIComponent(tab.id)}`}
            resetKey={session?.session_id}
          >
            {record.k ? <tab.render k={record.k} session={session} /> : null}
          </PluginMount>
        </TabsContent>
      ))}
    </Tabs>
  );
}
