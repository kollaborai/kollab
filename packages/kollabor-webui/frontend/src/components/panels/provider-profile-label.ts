export function providerProfileLabel(profileName: string): string {
  return profileName === "openai-oauth" ? "ChatGPT" : profileName;
}

/** What to say when a save did not reach the project folder's own copy, which comes first there (#3604). */
export function keptOldNotice(name: string, answer: { folder_kept_old?: string } | void): string {
  return answer?.folder_kept_old
    ? `Saved. This folder keeps its older settings for ${providerProfileLabel(name)}. ${answer.folder_kept_old}`
    : "";
}
