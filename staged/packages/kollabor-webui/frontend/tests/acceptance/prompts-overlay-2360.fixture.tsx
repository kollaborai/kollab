import { useState } from "react";
import { createRoot } from "react-dom/client";
import { PromptsView } from "../../src/components/prompts/PromptsPage";
import { roleGroups, variantOf } from "../../src/components/prompts/prompts-model";
import { FIXTURE_COMPOSITION, FIXTURE_LIBRARIES, FIXTURE_ROLES, FIXTURE_ROLE_SECTIONS } from "../fixtures/prompts";
import "../../src/styles.css";

const groups = roleGroups(FIXTURE_ROLE_SECTIONS, FIXTURE_LIBRARIES, variantOf(FIXTURE_COMPOSITION, "all"));
const selected = groups.flatMap((group) => group.rows).find((row) => row.id === "defaults:tool-workflow")!;
const noop = () => {};

function Fixture() {
  const [open, setOpen] = useState(true);
  return <div className="flex h-screen min-h-0 bg-background text-foreground">
    <PromptsView libraries={FIXTURE_LIBRARIES} roles={FIXTURE_ROLES} loadError={null}
      target={{ kind: "role", name: "coder" }} groups={groups} composition={FIXTURE_COMPOSITION}
      variant="all" selected={selected} stored={{ content: "Prompt text", changed: false }}
      draft="Prompt text" tab="edit" preview={null} busy={false} message={null} editorOpen={open}
      onOpenTarget={noop} onSelectRow={() => setOpen(true)} onToggleRow={noop} onVariant={noop}
      onAddVariant={noop} onAddLibrary={noop} onAddSection={noop} onDraftChange={noop}
      onTab={noop} onSave={noop} onReset={noop} onEditInLibrary={noop} onCloseEditor={() => setOpen(false)} />
  </div>;
}

createRoot(document.getElementById("root")!).render(<Fixture />);
