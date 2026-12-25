import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

/** A provider's models with on and off switches: only the ones left on show in the model pickers (#2343).
 * The default model always shows, so its switch stays on. All On and All Off act on the models the search shows. */
export function ModelVisibilityList({ models, hidden, defaultModel, search, onSearch, onHiddenChange, onDefaultChange, className, rowClassName, readOnly = false }: {
  models: string[];
  hidden: string[];
  defaultModel: string;
  search: string;
  onSearch: (value: string) => void;
  onHiddenChange: (hidden: string[]) => void;
  onDefaultChange?: (model: string) => void;
  className?: string;
  rowClassName?: string;
  readOnly?: boolean;
}) {
  const query = search.trim().toLocaleLowerCase();
  const shown = models.filter((model) => model.toLocaleLowerCase().includes(query));
  const switchable = shown.filter((model) => model !== defaultModel);
  const setAll = (on: boolean) => onHiddenChange(on
    ? hidden.filter((model) => !switchable.includes(model))
    : [...new Set([...hidden, ...switchable])]);
  return <>
    <div className="flex items-center gap-3"><Input aria-label="Search models" className="pointer-coarse:min-h-11" value={search} onChange={(event) => onSearch(event.target.value)} placeholder="Search models" /><div className="flex shrink-0 gap-3"><Button type="button" size="sm" variant="ghost" className="pointer-coarse:min-h-11" disabled={readOnly} onClick={() => setAll(true)}>All On</Button><Button type="button" size="sm" variant="ghost" className="pointer-coarse:min-h-11" disabled={readOnly} onClick={() => setAll(false)}>All Off</Button></div></div>
    {models.length ? <div data-model-catalog className={cn("max-h-64 overflow-y-auto rounded-lg px-3 max-sm:max-h-none max-sm:overflow-visible", className)}>{shown.map((model) => {
      const locked = model === defaultModel;
      return <div key={model} data-model-row className={cn("flex items-center justify-between gap-3 border-b last:border-b-0", rowClassName)}>
        <span className="min-w-0 flex-1 break-words font-mono text-sm">{model}</span>
        {locked ? <span className="text-muted-foreground shrink-0 text-xs">Default</span> : onDefaultChange ? <Button type="button" size="sm" variant="ghost" aria-label={`Set ${model} as default`} disabled={readOnly} onClick={() => onDefaultChange(model)}>Set as default</Button> : null}
        <Switch aria-label={`Show ${model}`} checked={locked || !hidden.includes(model)} disabled={locked || readOnly} onCheckedChange={(on) => onHiddenChange(on ? hidden.filter((item) => item !== model) : [...hidden, model])} />
      </div>;
    })}</div> : null}
    {models.length > 0 && shown.length === 0 ? <p className="text-muted-foreground text-sm">No models match this search.</p> : null}
    {models.length > 0 ? <p className="text-muted-foreground text-xs">Models switched off stay out of the model pickers.</p> : null}
  </>;
}
