"""System command handlers package."""

from .agent import AgentCommandHandler
from .artifact import ArtifactCommandHandler
from .context import ContextCommandHandler
from .directory import DirectoryCommandHandler
from .goal import GoalCommandHandler
from .loadout import LoadoutCommandHandler
from .login import LoginCommandHandler
from .model import ModelCommandHandler
from .providers import ProvidersCommandHandler
from .setup import SetupCommandHandler
from .skills import SkillCommandHandler
from .system import SystemCommandHandler
from .voicemode import VoiceModeCommandHandler

__all__ = [
    "AgentCommandHandler",
    "ArtifactCommandHandler",
    "ContextCommandHandler",
    "SkillCommandHandler",
    "ModelCommandHandler",
    "ProvidersCommandHandler",
    "DirectoryCommandHandler",
    "SystemCommandHandler",
    "LoginCommandHandler",
    "SetupCommandHandler",
    "LoadoutCommandHandler",
    "GoalCommandHandler",
    "VoiceModeCommandHandler",
]
