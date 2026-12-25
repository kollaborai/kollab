import { useState } from "react";
import { createRoot } from "react-dom/client";
import "@/styles.css";
import type { EngineApi, Profile } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

const api = {
  checkProvider: async () => ({ success: true, message: "Connected", models: ["claude-sonnet-5-5"] }),
  listModelChoices: async () => ({ choices: [] }),
  createProfile: async () => ({}), updateProfile: async () => ({}),
  createLoadout: async () => ({}), listLoadouts: async () => ({ loadouts: [] }),
  getJobs: async () => ({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
  putJobs: async () => ({}), panelAction: async () => ({}),
} as unknown as EngineApi;

export function Fixture() {
  const [profile, setProfile] = useState<Profile>({ name: "Work Claude", provider: "anthropic", model: "claude-sonnet-5-5" });
  (window as Window & { fixtureToggle?: () => void }).fixtureToggle = () => setProfile((current) => ({ ...current, api_key_env: current.api_key_env ? "" : "KOLLAB_WORK_CLAUDE_API_KEY" }));
  return <AddProviderDialog api={api} profiles={[]} open profile={profile} initialStep="connect" onOpenChange={() => {}} onSaved={() => {}} />;
}

createRoot(document.getElementById("root")!).render(<Fixture />);
