"""Team routes: list the teams and launch one into a folder (docs/specs/rosters-and-teams.md)."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request  # type: ignore[import-not-found]
from pydantic import BaseModel

from ..folders import agents_in_folder
from ..hub_bridge import HubBridge
from .rosters import folder_of, load, persona_dict
from .sessions import CreateSessionRequest, create_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/teams", tags=["teams"])
_bridge = HubBridge()


class LaunchTeamRequest(BaseModel):
    workspace: str
    # One profile for every member. Without it, each member's own; a member with none
    # starts on what POST /sessions picks when it is given no profile.
    profile: Optional[str] = None
    # A member-specific selection; an empty value explicitly requests its saved Profile.
    member_profiles: Optional[Dict[str, str]] = None
    members: Optional[List[str]] = None
    exclude: Optional[List[str]] = None
    lead: Optional[str] = None
    mission: Optional[str] = None


def team_dict(team: Any) -> Dict[str, Any]:
    return {
        "name": team.name,
        "description": team.description,
        "roster": team.roster,
        "lead": team.lead,
        "source": team.source,
        "path": str(team.path),
        "members": [
            {
                "persona": persona_dict(m.persona),
                "role": m.role,
                "agent": m.agent,
                "profile": m.profile,
                "prompt": m.prompt,
                "reports_to": m.reports_to,
            }
            for m in team.members
        ],
    }


@router.get("")
async def list_teams(
    workspace: Optional[str] = Query(None, description="Folder whose project teams apply"),
) -> Dict[str, Any]:
    lib = load(folder_of(workspace))
    return {"teams": [team_dict(t) for t in lib.teams.values()], "problems": list(lib.problems)}


@router.post("/{name}/launch")
async def launch_team(name: str, body: LaunchTeamRequest, request: Request) -> Dict[str, Any]:
    """Start selected members that are not already live in the folder, lead first.

    Each member starts through ``POST /sessions`` (same code, same registry), so it
    shows in the sidebar like any chat. A member already live is skipped, which makes
    a second call a no-op (every folder has its own hub, so a name live in another
    folder does not count), and a member that fails to start is reported without
    stopping the rest.
    """
    from plugins.hub.rosters import (
        LibraryError,
        effective_team,
        team_launch_order,
        team_member_prompt,
    )

    folder = folder_of(body.workspace)
    team = load(folder).teams.get(name)
    if team is None:
        raise HTTPException(status_code=404, detail=f"team '{name}' not found")
    try:
        team, excluded = effective_team(
            team, members=body.members, exclude=body.exclude, lead=body.lead
        )
    except LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    members_by_name = {member.persona.name: member for member in team.members}
    member_profiles = body.member_profiles or {}
    for member_name in member_profiles:
        if member_name not in members_by_name:
            raise HTTPException(
                status_code=400, detail=f"member '{member_name}' is not selected"
            )

    # Validate each effective Profile before starting anyone, using the same
    # folder-scoped lookup as POST /sessions.
    selected_profiles: Dict[str, Optional[str]] = {}
    profile_manager = None
    if member_profiles:
        from kollabor_ai import ProfileManager

        profile_manager = ProfileManager(local_folder=Path(folder)) if folder else ProfileManager()
    for member in team.members:
        member_name = member.persona.name
        if member_name in member_profiles:
            selected_profile = member_profiles[member_name] or member.profile or member.persona.profile
        else:
            selected_profile = body.profile or member.profile or member.persona.profile
        selected_profiles[member_name] = selected_profile or None
        if profile_manager:
            profile_to_check = selected_profile or profile_manager.active_profile_name
            if profile_to_check and not profile_manager.get_profile(profile_to_check):
                raise HTTPException(
                    status_code=400, detail=f"Profile '{profile_to_check}' not found"
                )

    result: Dict[str, Any] = {
        "team": team.name,
        "workspace": folder,
        "started": [],
        "skipped": [],
        "failed": [],
        "sessions": [],
        "excluded": excluded,
    }
    notes: List[str] = []
    for member in team_launch_order(team):
        persona = member.persona
        if any(
            a.get("identity") == persona.name
            for a in agents_in_folder(_bridge.get_agents(use_cache=False), folder)
        ):
            result["skipped"].append({"persona": persona.name, "reason": "live"})
            if persona.name == team.lead and body.mission:
                notes.append(f"mission not sent, {team.lead} is already live")
            continue
        ref = f"{persona.roster}/{persona.name}" if persona.roster else persona.name
        try:
            session = await create_session(
                CreateSessionRequest(
                    profile=selected_profiles[persona.name],
                    agent=member.agent or None,
                    identity=ref,
                    launch_brief=team_member_prompt(team, member),
                    workspace=folder,
                ),
                request,
            )
        except HTTPException as exc:
            result["failed"].append({"persona": persona.name, "error": str(exc.detail)})
            if persona.name == team.lead and body.mission:
                notes.append(f"mission not sent, {team.lead} failed to start")
            continue
        result["started"].append(persona.name)
        result["sessions"].append(session)
        if body.mission and persona.name == team.lead:
            try:
                from ..server import get_session_registry

                session_id = session.get("session_id") if isinstance(session, dict) else None
                engine_session = get_session_registry().get(session_id)
                if engine_session is None:
                    raise RuntimeError("session is not registered")
                accepted = await engine_session.send_message(body.mission)
                if not accepted.get("accepted"):
                    reason = accepted.get("message") or accepted.get("reason") or "rejected"
                    notes.append(f"mission not sent to {team.lead}: {reason}")
            except Exception as exc:
                logger.warning("team mission for %s was not sent: %s", team.lead, exc)
                notes.append(f"mission not sent to {team.lead}: {exc}")
    if notes:
        result["notes"] = notes
    return result
