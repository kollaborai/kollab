"""Atomic storage for the user's named agents."""

import json
import os
import re
import tempfile
from pathlib import Path

from kollabor_agent.agent_manager import AgentManager
from kollabor_agent.agent_types import AgentTypeStore
from kollabor_config.config_utils import get_config_directory
from kollabor_config.file_lock import locked_file

_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class AgentNameConflict(ValueError):
    pass


def save_agent(name: str, display_name: str, agent: str, folder: Path):
    from plugins.hub.rosters import load_library, parse_roster

    if not _NAME.fullmatch(name) or len(name) > 40:
        raise ValueError("Invalid agent name.")
    if not isinstance(display_name, str) or not display_name.strip():
        raise ValueError("Enter an agent name.")
    if not isinstance(agent, str) or not AgentTypeStore.valid_identifier(agent):
        raise ValueError("Choose an agent type with a bundle.")
    try:
        AgentTypeStore().get(agent)
    except (FileNotFoundError, ValueError) as exc:
        raise ValueError("Choose an agent type with a bundle.") from exc
    if AgentManager(project_path=folder).find_agent_dir(agent) is None:
        raise ValueError("Choose an agent type with a bundle.")

    root = get_config_directory() / "rosters"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "my-agents.json"
    temporary = None
    with locked_file(root / ".my-agents.lock", "a+", private=True):
        library = load_library(folder)
        if any(
            p.name == name for key, roster in library.rosters.items() if key != "my-agents" for p in roster.personas
        ):
            raise AgentNameConflict("That name belongs to another roster's agent.")
        if name in library.inline:
            raise AgentNameConflict("That name belongs to another roster's agent.")
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            parsed = parse_roster(data, path, "user")
            if len(parsed.personas) != len(data["personas"]):
                raise ValueError("Could not read saved agents.")
        else:
            data = {"name": "my-agents", "display_name": "My Agents", "avatar": {"kind": "gem"}, "personas": []}
        item = {"name": name, "display_name": display_name.strip(), "agent": agent, "avatar": {"kind": "gem"}}
        for index, existing in enumerate(data["personas"]):
            if existing.get("name") == name:
                data["personas"][index] = {**existing, **item}
                break
        else:
            data["personas"].append(item)
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=root, prefix=".my-agents-", suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return next(p for p in parse_roster(data, path, "user").personas if p.name == name)
