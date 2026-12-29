/** The most an agent may spend in one chat (#2168): its row in Session Controls, and the notice of an agent that paused there. */
import { useState } from "react";
import { DollarCircleFilled, TickCircleFilled } from "@aliimam/icons";
import type { SpendLimit } from "@/api";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const CHOICES = [null, 1, 5, 20];
const FAILED = "Couldn't change the limit. Try again.";

/** Asks the agent for another limit. Rejects when it refuses. */
type ChangeLimit = (limitUsd: number | null) => Promise<void>;

function useChange(onChange: ChangeLimit) {
  // The limit that is being asked for, while the request runs.
  const [asked, setAsked] = useState<number | null | undefined>(undefined);
  const [failed, setFailed] = useState(false);
  const change = async (next: number | null) => {
    setFailed(false);
    setAsked(next);
    try {
      await onChange(next);
    } catch {
      setFailed(true);
    } finally {
      setAsked(undefined);
    }
  };
  return { asked, failed, change };
}

export function SpendLimitRow({ spend, open, onOpenChange, onChange, rowClass }: {
  spend: SpendLimit;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChange: ChangeLimit;
  /** The look of the rows around it. */
  rowClass: string;
}) {
  const [custom, setCustom] = useState<string | null>(null);
  const { asked, failed, change } = useChange(onChange);
  const limit = asked === undefined ? spend.limit_usd : asked;
  const label = !spend.price_known ? "No price known" : limit === null ? "Off" : `$${spend.used_usd.toFixed(2)} of $${limit}`;
  const choose = (next: number | null) => {
    onOpenChange(false);
    setCustom(null);
    if (next !== spend.limit_usd) void change(next);
  };
  const tick = <span className="ml-auto"><TickCircleFilled className="text-highlight size-3.5" /></span>;
  const isCustom = !CHOICES.includes(limit);
  const customOk = custom !== null && /^\d+$/.test(custom) && Number(custom) >= 1 && Number(custom) <= 1000;
  return (
    <MenuHoverCard card={MENU_CARDS.spendLimit} off={open}>
      <div className="flex min-w-0 flex-col gap-0.5">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-label={`Spend limit: ${label}`}
          aria-expanded={open}
          aria-controls="spend-limit-options"
          // Without a price nothing can be counted, so there is nothing to choose.
          disabled={asked !== undefined || (!spend.price_known && limit === null)}
          className={cn(rowClass, open && "bg-accent text-accent-foreground")}
          onClick={() => onOpenChange(!open)}
        >
          <DollarCircleFilled className="size-3.5" />
          <span>Spend Limit</span>
          <span className="text-muted-foreground ml-auto tabular-nums">{label}</span>
        </Button>
        {open ? (
          <div id="spend-limit-options" role="group" aria-label="Spend limit" className="bg-foreground/[0.04] flex flex-col gap-0.5 rounded-lg p-1">
            {(spend.price_known ? CHOICES : [null]).map((value) => (
              <Button
                key={value ?? "off"}
                type="button"
                variant="ghost"
                size="sm"
                aria-pressed={limit === value}
                className={cn(rowClass, "pl-7", limit === value && "text-foreground font-medium")}
                onClick={() => choose(value)}
              >
                <span>{value === null ? "Off" : `$${value}`}</span>
                {limit === value ? tick : null}
              </Button>
            ))}
            {spend.price_known ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-pressed={isCustom}
                aria-expanded={custom !== null}
                className={cn(rowClass, "pl-7", isCustom && "text-foreground font-medium")}
                onClick={() => setCustom(custom === null ? String(isCustom ? limit : "") : null)}
              >
                <span>Other…</span>
                {isCustom ? tick : null}
              </Button>
            ) : null}
            {custom !== null ? (
              <form
                className="flex items-center gap-2 py-1 pr-1 pl-7"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (customOk) choose(Number(custom));
                }}
              >
                <span aria-hidden className="text-muted-foreground text-xs">$</span>
                <Input
                  autoFocus
                  inputMode="numeric"
                  aria-label="Limit in whole dollars from 1 to 1000"
                  placeholder="1 to 1000"
                  className="h-7 px-2 pointer-coarse:h-11"
                  value={custom}
                  onChange={(event) => setCustom(event.target.value.trim())}
                />
                <Button type="submit" size="sm" className="h-7 pointer-coarse:min-h-11" disabled={!customOk}>Set</Button>
              </form>
            ) : null}
            <p className="text-muted-foreground px-2 py-1 pl-7 text-xs">Counted at API prices.</p>
          </div>
        ) : null}
        {failed ? <p role="alert" className="text-destructive px-2 text-xs">{FAILED}</p> : null}
      </div>
    </MenuHoverCard>
  );
}

export function SpendLimitNotice({ spend, agent, onRaise, onChange }: {
  spend: SpendLimit;
  /** The name in the chat's header. */
  agent: string;
  /** Shows the limit's choices. */
  onRaise: () => void;
  onChange: ChangeLimit;
}) {
  const { asked, failed, change } = useChange(onChange);
  const text = spend.price_known
    ? `${agent} paused at its $${spend.limit_usd} limit.`
    : `${agent} paused. Kollab doesn't know what this model costs.`;
  return (
    <div data-slot="spend-limit-notice" role="status" className="bg-muted text-foreground flex min-w-0 items-center gap-3 rounded-md px-4 py-2 text-sm">
      <span className="min-w-0 flex-1">{failed ? FAILED : text}</span>
      <Button
        type="button"
        size="sm"
        className="pointer-coarse:min-h-11"
        disabled={asked !== undefined}
        onClick={spend.price_known ? onRaise : () => void change(null)}
      >
        {spend.price_known ? "Raise Limit" : "Turn Off Limit"}
      </Button>
    </div>
  );
}
