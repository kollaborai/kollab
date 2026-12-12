import { MetaballLoader } from "@/components/ui/metaball-loader";
import { useEffect, useState } from "react";
import { ArrowCircleLeftFilled, RefreshFilled, FlashFilled, RotateLeftFilled } from "@aliimam/icons";
import type { EngineApi, Loadout, Team, TeamLaunchResult } from "@/api";
import { Avatar } from "@/components/agents/Avatar";
import { effectiveTeam, launchLines, teamRows } from "@/components/agents/team-model";
import type { TeamSelectionPreference } from "@/components/agents/team-preferences";
import { bundleName, titleCase } from "@/components/panels/panel-model";
import { WorkspacePicker } from "@/components/shell/WorkspacePicker";
import { Button } from "@/components/ui/button";
import { DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";

const TEAM_DEFAULT_PROFILE = "__team_member_profiles__";
const TEAM_NO_PROFILE = "__team_no_profile__";

type LaunchFeedback = { lines: ReturnType<typeof launchLines>; error: string };

export function TeamLaunchSheet({
  api,
  team,
  folder,
  onFolderChange,
  loadouts,
  preference,
  onPreferenceChange,
  onResetSelection,
  persistenceWarning,
  teamLookupLoading,
  teamLookupError,
  onBack,
  onLaunched,
}: {
  api: EngineApi;
  team: Team;
  folder: string;
  onFolderChange: (folder: string) => void;
  loadouts: Loadout[];
  preference: TeamSelectionPreference;
  onPreferenceChange: (preference: TeamSelectionPreference) => void;
  onResetSelection: () => void;
  persistenceWarning: string;
  teamLookupLoading: boolean;
  teamLookupError: string;
  onBack: () => void;
  onLaunched: () => void;
}) {
  const [selectedProfile, setSelectedProfile] = useState(TEAM_DEFAULT_PROFILE);
  const [memberProfileValues, setMemberProfiles] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      team.members.map((member) => [
        member.persona.name,
        member.profile || member.persona.profile || "",
      ]),
    ),
  );
  const [memberFolders, setMemberFolders] = useState<Record<string, string>>({});
  const [mission, setMission] = useState("");
  const [launching, setLaunching] = useState(false);
  const [feedback, setFeedback] = useState<LaunchFeedback | null>(null);
  useEffect(() => {
    setMemberProfiles(
      Object.fromEntries(
        team.members.map((member) => [
          member.persona.name,
          member.profile || member.persona.profile || "",
        ]),
      ),
    );
    setMemberFolders({});
    setSelectedProfile(TEAM_DEFAULT_PROFILE);
  }, [team]);
  useEffect(() => setFeedback(null), [folder, team.name]);
  const teamNames = team.members.map((member) => member.persona.name);
  const selectedSet = new Set(preference.members.filter((name) => teamNames.includes(name)));
  const selectedMembers = teamNames.filter((name) => selectedSet.has(name));
  const validLead = selectedSet.has(preference.lead);
  const preview = effectiveTeam(team, selectedMembers, preference.lead);
  const nameOf = (name: string) =>
    team.members.find((member) => member.persona.name === name)?.persona.display_name || name;
  const excluded = team.members.filter((member) => !selectedSet.has(member.persona.name));

  const updateMembers = (name: string, checked: boolean) => {
    const next = new Set(selectedSet);
    if (checked) next.add(name);
    else next.delete(name);
    onPreferenceChange({
      ...preference,
      members: teamNames.filter((memberName) => next.has(memberName)),
    });
    setFeedback(null);
  };

  const launch = async () => {
    if (!preview || launching || teamLookupLoading || teamLookupError) return;
    setLaunching(true);
    setFeedback(null);
    try {
      // The empty folder is the engine's default; the launch endpoint expects its path.
      const target = folder || (await api.listWorkspaces()).home.path;
      const changedProfiles = Object.fromEntries(
        team.members
          .filter((member) => selectedSet.has(member.persona.name))
          .flatMap((member) => {
            const name = member.persona.name;
            const savedProfile = member.profile || member.persona.profile || "";
            const memberProfiles = memberProfileValues;
            const selected = memberProfiles[name] ?? savedProfile;
            return memberProfiles[name] !== savedProfile ? [[name, selected]] : [];
          }),
      );
      const changedFolders = Object.fromEntries(
        team.members
          .filter((member) => selectedSet.has(member.persona.name))
          .flatMap((member) => {
            const name = member.persona.name;
            const selected = memberFolders[name] ?? folder;
            return selected && selected !== target ? [[name, selected]] : [];
          }),
      );
      const result: TeamLaunchResult = await api.launchTeam(team.name, target, "", {
        members: selectedMembers,
        memberProfiles: changedProfiles,
        memberFolders: changedFolders,
        lead: preference.lead,
        mission: mission.trim(),
      });
      setFeedback({ lines: launchLines(result, nameOf), error: "" });
      onLaunched();
    } catch (reason) {
      setFeedback({ lines: [], error: reason instanceof Error ? reason.message : String(reason) });
    } finally {
      setLaunching(false);
    }
  };

  return (
    <>
      <div className="flex shrink-0 items-center gap-2 px-5 pt-4 pointer-coarse:pr-12">
        <Button type="button" variant="ghost" size="sm" onClick={onBack} className="pointer-coarse:min-h-11">
          <ArrowCircleLeftFilled className="size-4" />
          Teams
        </Button>
        <span className="text-muted-foreground ml-auto text-xs">{team.members.length} members</span>
      </div>
      <DialogHeader className="px-5 pt-2 pb-3 text-left">
        <DialogTitle>Launch {titleCase(team.name)}</DialogTitle>
        <DialogDescription>
          Choose where and how this team starts. The preview shows the reporting tree
          after omitted members are removed.
        </DialogDescription>
        {teamLookupLoading ? (
          <p role="status" className="text-muted-foreground text-xs">Checking this team's configuration in the selected folder…</p>
        ) : null}
        {teamLookupError ? (
          <p role="alert" className="text-destructive text-xs">{teamLookupError}</p>
        ) : null}
      </DialogHeader>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto px-5 pb-4 sm:space-y-5">
        <div className="grid grid-cols-[4.75rem_minmax(0,1fr)] items-center gap-x-3 gap-y-2.5">
          <Label htmlFor="team-launch-folder" className="text-muted-foreground text-xs font-normal">
            Folder
          </Label>
          <WorkspacePicker id="team-launch-folder" api={api} value={folder} onChange={onFolderChange} />
          <Label htmlFor="team-launch-profile" className="text-muted-foreground text-xs font-normal">
            Profile
          </Label>
          <Select
            disabled={launching || teamLookupLoading || Boolean(teamLookupError)}
            value={selectedProfile || TEAM_DEFAULT_PROFILE}
            onValueChange={(value) => {
              setSelectedProfile(value);
              setMemberProfiles(
                Object.fromEntries(
                  team.members.map((member) => [
                    member.persona.name,
                    value === TEAM_DEFAULT_PROFILE
                      ? member.profile || member.persona.profile || ""
                      : value,
                  ]),
                ),
              );
            }}
          >
            <SelectTrigger id="team-launch-profile" size="sm" className="min-h-11 w-full pointer-coarse:min-h-11">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={TEAM_DEFAULT_PROFILE}>Use each member's profile</SelectItem>
              {loadouts.map((entry) => (
                <SelectItem key={entry.name} value={entry.name}>
                  {entry.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <section aria-labelledby="team-launch-members-heading">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 id="team-launch-members-heading" className="text-sm font-semibold">Members</h3>
              <p className="text-muted-foreground mt-0.5 text-xs">
                Unselected managers are bypassed so retained reports stay connected.
              </p>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="pointer-coarse:min-h-11"
              disabled={launching || teamLookupLoading || Boolean(teamLookupError)}
              onClick={onResetSelection}
            >
              <RotateLeftFilled className="size-3.5" />
              Reset
            </Button>
          </div>
          {persistenceWarning ? (
            <p role="status" className="text-muted-foreground mt-2 text-xs">{persistenceWarning}</p>
          ) : null}
          <div className="mt-3 hidden grid-cols-[minmax(0,1.3fr)_minmax(5rem,.8fr)_minmax(8rem,1fr)_minmax(6rem,.7fr)] gap-2 px-2 text-muted-foreground text-xs sm:grid">
            <span />
            <span>Agent Type</span>
            <span>Profile</span>
            <span>Folder</span>
          </div>
          <fieldset className="mt-2 grid gap-1.5">
            <legend className="sr-only">Choose team members</legend>
            {team.members.map((member) => {
              const name = member.persona.name;
              const checked = selectedSet.has(name);
              const seat = member;
              const persona = member.persona;
              const savedProfile = seat.profile || persona.profile || "";
              const selectedMemberProfile = memberProfileValues[name] ?? savedProfile;
              return (
                <div
                  key={name}
                  className="hover:bg-accent/50 grid min-w-0 grid-cols-1 items-center gap-2 rounded-lg px-2 py-2 pointer-coarse:min-h-11 sm:grid-cols-[minmax(0,1.3fr)_minmax(5rem,.8fr)_minmax(8rem,1fr)_minmax(6rem,.7fr)]"
                >
                  <div className="order-1 flex min-w-0 items-center gap-2">
                    <label className="flex shrink-0 items-center pointer-coarse:min-h-11">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={launching || teamLookupLoading || Boolean(teamLookupError)}
                        onChange={(event) => updateMembers(name, event.target.checked)}
                        aria-label={`Include ${member.persona.display_name}`}
                        className="accent-primary size-4 shrink-0"
                      />
                    </label>
                    <Avatar
                      gem={name}
                      avatar={member.persona.avatar}
                      displayName={member.persona.display_name}
                      folder={folder}
                      caste={member.persona.caste}
                      color={member.persona.color}
                      state="idle"
                      live
                      season="auto"
                      size={30}
                    />
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-sm font-medium">{member.persona.display_name}</span>
                      <span className="text-muted-foreground truncate text-xs">
                        {member.role || titleCase(member.persona.caste)}
                        {member.reports_to ? ` · Reports to ${titleCase(member.reports_to)}` : ""}
                      </span>
                    </span>
                  </div>
                  <span className="order-1 text-muted-foreground truncate text-xs sm:order-2">
                    {bundleName(member.agent || member.persona.agent)}
                  </span>
                  <span className="order-2 text-muted-foreground text-xs sm:hidden">Profile</span>
                  <Select
                    disabled={launching || teamLookupLoading || Boolean(teamLookupError)}
                    value={selectedMemberProfile || TEAM_NO_PROFILE}
                    onValueChange={(rawValue) => {
                      const memberProfiles = { ...memberProfileValues };
                      const value = rawValue === TEAM_NO_PROFILE ? "" : rawValue;
                      memberProfiles[name] = value;
                      setMemberProfiles(memberProfiles);
                      setSelectedProfile(TEAM_DEFAULT_PROFILE);
                    }}
                  >
                    <SelectTrigger
                      aria-label={`Profile for ${member.persona.display_name}`}
                      className="order-2 min-h-11 w-full pointer-coarse:min-h-11 sm:order-3"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {!savedProfile ? <SelectItem value={TEAM_NO_PROFILE}>No Profile</SelectItem> : null}
                      {selectedMemberProfile && !loadouts.some((entry) => entry.name === selectedMemberProfile) ? (
                        <SelectItem value={selectedMemberProfile}>{selectedMemberProfile} · Saved</SelectItem>
                      ) : null}
                      {loadouts.map((entry) => (
                        <SelectItem key={entry.name} value={entry.name}>{entry.name}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <span className="order-3 text-muted-foreground text-xs sm:hidden">Folder</span>
                  <div className="order-3 sm:hidden">
                    <WorkspacePicker
                      api={api}
                      id={`team-launch-member-folder-${name}-mobile`}
                      ariaLabel={`Folder for ${member.persona.display_name}`}
                      absolute
                      value={memberFolders[name] ?? folder}
                      displayValue={
                        memberFolders[name] && memberFolders[name] !== folder
                          ? memberFolders[name].split("/").filter(Boolean).pop() || memberFolders[name]
                          : "Team Folder"
                      }
                      displayValueMono={Boolean(memberFolders[name] && memberFolders[name] !== folder)}
                      onChange={(path) => {
                        const next = { ...memberFolders };
                        if (path === folder || (!path && !folder)) delete next[name];
                        else next[name] = path;
                        setMemberFolders(next);
                      }}
                    />
                  </div>
                  <div className="order-4 hidden sm:block">
                    <WorkspacePicker
                      api={api}
                      id={`team-launch-member-folder-${name}`}
                      ariaLabel={`Folder for ${member.persona.display_name}`}
                      absolute
                      value={memberFolders[name] ?? folder}
                      displayValue={
                        memberFolders[name] && memberFolders[name] !== folder
                          ? memberFolders[name].split("/").filter(Boolean).pop() || memberFolders[name]
                          : "Team Folder"
                      }
                      displayValueMono={Boolean(memberFolders[name] && memberFolders[name] !== folder)}
                      onChange={(path) => {
                        const next = { ...memberFolders };
                        if (path === folder || (!path && !folder)) delete next[name];
                        else next[name] = path;
                        setMemberFolders(next);
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </fieldset>
        </section>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="team-launch-lead" className="text-sm font-semibold">Team lead</Label>
            <Select
              disabled={launching || teamLookupLoading || Boolean(teamLookupError)}
              value={validLead ? preference.lead : ""}
              onValueChange={(lead) => {
                onPreferenceChange({ ...preference, lead });
                setFeedback(null);
              }}
            >
              <SelectTrigger id="team-launch-lead" className="min-h-11 w-full pointer-coarse:min-h-11">
                <SelectValue placeholder="Choose a replacement lead" />
              </SelectTrigger>
              <SelectContent>
                {team.members.filter((member) => selectedSet.has(member.persona.name)).map((member) => (
                  <SelectItem key={member.persona.name} value={member.persona.name}>
                    {member.persona.display_name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {!validLead ? (
              <p role="alert" className="text-destructive text-xs">
                Choose a selected member as lead before launching.
              </p>
            ) : null}
            {!selectedMembers.length ? (
              <p role="alert" className="text-destructive text-xs">Select at least one member.</p>
            ) : null}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="team-launch-mission" className="text-sm font-semibold">Mission</Label>
            <textarea
              id="team-launch-mission"
              className="border-input placeholder:text-muted-foreground focus-visible:ring-ring min-h-20 w-full rounded-md border bg-background px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:min-h-20"
              value={mission}
              disabled={launching || teamLookupLoading || Boolean(teamLookupError)}
              onChange={(event) => setMission(event.target.value)}
              placeholder="Optional task or mission for the team lead"
              rows={3}
            />
          </div>
        </div>

        <section aria-labelledby="team-launch-preview-heading" className="bg-muted/40 rounded-xl p-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 id="team-launch-preview-heading" className="text-sm font-semibold">Effective reporting tree</h3>
            <span className="text-muted-foreground text-xs">
              {selectedMembers.length} selected · {excluded.length} not selected
            </span>
          </div>
          {preview ? (
            <ul className="mt-2 flex flex-col">
              {teamRows(preview).map((row) => (
                <li
                  key={row.member.persona.name}
                  style={row.depth ? { paddingLeft: `${row.depth * 1.25}rem` } : undefined}
                  className="flex min-w-0 flex-col py-1"
                >
                  <span className="min-w-0 break-words text-xs font-medium">
                    {row.member.persona.display_name}
                    {row.lead ? <span className="text-muted-foreground font-normal"> · Lead</span> : null}
                  </span>
                  <span className="text-muted-foreground min-w-0 break-words text-xs">
                    {row.member.role || bundleName(row.member.agent)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground mt-2 text-xs">Select members and choose a selected lead to preview.</p>
          )}
          {excluded.length ? (
            <p className="text-muted-foreground mt-2 text-xs">
              Not selected: {excluded.map((member) => member.persona.display_name).join(", ")}
            </p>
          ) : null}
        </section>

        {feedback ? (
          <div role={feedback.error ? "alert" : "status"} className="space-y-1 text-xs">
            {feedback.error ? <p className="text-destructive break-words">{feedback.error}</p> : null}
            {feedback.lines.map((line) => (
              <p key={line.label} className={cn("break-words", line.failed && "text-destructive")}>
                <span className="font-medium">{line.label}</span>
                <span className="text-muted-foreground"> · {line.text}</span>
              </p>
            ))}
            {!feedback.error && !feedback.lines.length ? (
              <p className="text-muted-foreground">Nothing to start; the selected members are already running.</p>
            ) : null}
          </div>
        ) : null}
      </div>
      <div className="bg-foreground/[0.04] flex shrink-0 items-center justify-between gap-2 px-5 py-3">
        <span className="text-muted-foreground text-xs">
          {selectedMembers.length} of {team.members.length} members selected
        </span>
        <Button
          type="button"
          className="pointer-coarse:min-h-11"
          disabled={!preview || launching || teamLookupLoading || Boolean(teamLookupError)}
          onClick={() => void launch()}
        >
          {launching ? <MetaballLoader size={16} aria-hidden="true" /> : <FlashFilled className="size-4" />}
          Launch Team
        </Button>
      </div>
    </>
  );
}
