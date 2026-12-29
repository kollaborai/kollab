// #3353: while the page has no provider list, a new session must not start on the form's placeholder.
import { expect, it } from "vitest";
import { resolveStartChoice } from "../src/components/shell/pick-start";

const placeholder = { profile: "default", provider: "", model: "", effort: "" };
const folderDefault = { profile: "local", provider: "custom", model: "m-folder", effort: "" };

it.each([null, undefined])("reads the default of the engine's own folder when the page has no answer (%s)", async (startedFor) => {
  const start = (folder: string, pickedByHand = false) =>
    resolveStartChoice({
      shown: placeholder,
      folder,
      startedFor,
      pickedByHand,
      forOfflineAgent: false,
      folderDefault: async () => folderDefault,
    });
  expect(await start("")).toBe(folderDefault);
  expect(await start("/work")).toBe(folderDefault);
  expect(await start("", true)).toBe(placeholder); // picked by hand
});
