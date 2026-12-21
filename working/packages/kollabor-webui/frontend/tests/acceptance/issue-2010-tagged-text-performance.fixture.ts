import { splitPluginTags } from "../../src/plugins/tagged-text";

declare global {
  interface Window {
    __issue2010Result?: {
      openTagCount: number;
      closeTagCount: number;
      inputLength: number;
      partCount: number;
      unmatchedPrefixLength: number;
      finalTag: { name: string; content: string } | null;
      elapsedMs: number;
    };
  }
}

const openTagCount = 200000;
const input = "<x>".repeat(openTagCount) + "</x>";
const started = performance.now();
const parts = splitPluginTags(input, ["x"]);
const elapsedMs = performance.now() - started;
const prefix = parts[0];
const final = parts.at(-1);
const finalTag = final?.type === "tag" ? { name: final.name, content: final.content } : null;

if (prefix?.type !== "text" || !finalTag) throw new Error("The browser parser did not return the final matched tag.");

const renderedTag = document.createElement("strong");
renderedTag.dataset.issue2010MatchedTag = "";
renderedTag.textContent = `Matched <${finalTag.name}> tag`;
const renderedContent = document.createElement("p");
renderedContent.textContent = finalTag.content.length === 0
  ? "Tag content: empty (0 characters)"
  : `Tag content: ${finalTag.content.length} characters`;
const result = document.querySelector("#result");
result?.append(renderedTag, renderedContent);

window.__issue2010Result = {
  openTagCount,
  closeTagCount: 1,
  inputLength: input.length,
  partCount: parts.length,
  unmatchedPrefixLength: prefix.text.length,
  finalTag,
  elapsedMs: Number(elapsedMs.toFixed(1)),
};
document.body.dataset.staged = "true";
