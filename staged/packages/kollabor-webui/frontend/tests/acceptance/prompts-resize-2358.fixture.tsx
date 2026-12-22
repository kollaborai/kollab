import { createRoot } from "react-dom/client";
import type { PromptsApi } from "../../src/prompts-api";
import { PromptsPage } from "../../src/components/prompts/PromptsPage";
import "../../src/styles.css";
import {
  FIXTURE_COMPOSITION,
  FIXTURE_LIBRARIES,
  FIXTURE_ROLE_SECTIONS,
  FIXTURE_ROLES,
} from "../fixtures/prompts";

const api = {
  listLibraries: async () => ({ libraries: FIXTURE_LIBRARIES, roles: FIXTURE_ROLES }),
  listSections: async () => ({ sections: FIXTURE_ROLE_SECTIONS }),
  getComposition: async () => FIXTURE_COMPOSITION,
} as unknown as PromptsApi;

createRoot(document.getElementById("root")!).render(<PromptsPage api={api} />);
