export function providerProfileLabel(profileName: string): string {
  return profileName === "openai-oauth" ? "ChatGPT" : profileName;
}
