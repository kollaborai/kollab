"""Resume conversation plugin for session management."""

import json
import logging
from copy import deepcopy
from datetime import datetime
from pathlib import PureWindowsPath
from typing import Any, Dict, List, Optional

from kollabor_ai.message_content import content_to_text
from kollabor_ai.session_naming import strip_session_decorations
from kollabor_events.data_models import (
    ConversationMetadata,
)
from kollabor_events.models import (
    CommandCategory,
    CommandDefinition,
    CommandMode,
    CommandResult,
    Event,
    SlashCommand,
    UIConfig,
)
from kollabor_tui.visual_effects import AgnosterSegment

logger = logging.getLogger(__name__)

# Metadata that names a message and is the same in the live and the saved record.
_MESSAGE_ID_KEYS = ("request_id", "turn_id", "voice_turn_id", "compaction_id", "hidden")


class ResumeConversationPlugin:
    """Plugin for resuming previous conversations."""

    plugin_description = "Lets you reopen, browse or branch from a previous conversation."
    plugin_surface = "terminal"

    def __init__(self, **kwargs) -> None:
        """Initialize the resume conversation plugin."""
        self.name = "resume_conversation"
        self.version = "1.0.0"
        self.description = "Resume previous conversation sessions"
        self.enabled = True
        self.logger = logger

        # Dependencies (will be injected during initialization)
        self.conversation_manager: Optional[Any] = None
        self.conversation_logger: Optional[Any] = None
        self.event_bus: Optional[Any] = None
        self.config: Optional[Any] = None
        self.llm_service: Optional[Any] = None
        self.renderer: Optional[Any] = None

    async def initialize(self, event_bus, config, **kwargs) -> None:
        """Initialize the plugin and register commands.

        Args:
            event_bus: Application event bus.
            config: Configuration manager.
            **kwargs: Additional initialization parameters.
        """
        try:
            self.event_bus = event_bus
            self.config = config

            if self.config and not self.config.get(
                "plugins.resume_conversation.enabled", True
            ):
                self.enabled = False
                self.logger.info("Resume conversation plugin disabled by config")
                return

            # Get dependencies from kwargs
            self.conversation_manager = kwargs.get("conversation_manager")
            self.conversation_logger = kwargs.get("conversation_logger")
            self.llm_service = kwargs.get("llm_service")
            self.renderer = kwargs.get("renderer")

            # Get command registry
            command_registry = kwargs.get("command_registry")
            if not command_registry:
                self.logger.warning(
                    "No command registry provided, resume commands not registered"
                )
                return

            # Register resume command
            self._register_resume_commands(command_registry)

            # Register status view
            await self._register_status_view()

            self.logger.info("Resume conversation plugin initialized successfully")

        except Exception as e:
            self.logger.error(f"Error initializing resume conversation plugin: {e}")
            raise

    async def _register_status_view(self) -> None:
        """Register resume conversation status view.

        DEPRECATED: Old status view API no longer exists.
        Use widget system instead.
        """
        pass

    def _get_status_content(self) -> List[str]:
        """Get resume conversation status (agnoster style)."""
        try:
            seg = AgnosterSegment()
            seg.add_lime("Resume", "dark")
            seg.add_cyan("/resume", "dark")
            seg.add_neutral("restore previous sessions", "mid")
            return [seg.render()]

        except Exception as e:
            self.logger.error(f"Error getting status content: {e}")
            seg = AgnosterSegment()
            seg.add_neutral("Resume: Error", "dark")
            return [seg.render()]

    def _register_resume_commands(self, command_registry) -> None:
        """Register resume-related commands.

        Args:
            command_registry: Command registry for registration.
        """
        try:
            # Main resume command
            resume_command = CommandDefinition(
                name="resume",
                description="Continue a previous conversation",
                handler=self.handle_resume,
                plugin_name=self.name,
                category=CommandCategory.CONVERSATION,
                mode=CommandMode.STATUS_TAKEOVER,
                # A picker with no web screen (#2671).
                terminal_only=True,
                aliases=["restore", "continue"],
                icon="[⏯]",
                ui_config=UIConfig(
                    type="modal", title="Resume Conversation", height=20, width=80
                ),
                cli_hidden=False,
            )
            command_registry.register_command(resume_command)

            # Session browser - browse, search, and resume conversations
            sessions_command = CommandDefinition(
                name="sessions",
                description="Browse, search, and resume conversations",
                handler=self.handle_sessions,
                plugin_name=self.name,
                category=CommandCategory.CONVERSATION,
                mode=CommandMode.STATUS_TAKEOVER,
                # A picker with no web screen (#2671).
                terminal_only=True,
                aliases=["history", "fork", "forks"],
                icon="[≡]",
                ui_config=UIConfig(
                    type="modal", title="Conversation History", height=20, width=80
                ),
                cli_hidden=False,
            )
            command_registry.register_command(sessions_command)

            # Branch command
            branch_command = CommandDefinition(
                name="branch",
                description="Fork conversation from a specific message",
                handler=self.handle_branch,
                plugin_name=self.name,
                category=CommandCategory.CONVERSATION,
                mode=CommandMode.STATUS_TAKEOVER,
                # A picker with no web screen (#2671).
                terminal_only=True,
                aliases=[],
                icon="[⑂]",
                ui_config=UIConfig(
                    type="modal", title="Branch Conversation", height=20, width=80
                ),
                cli_hidden=False,
            )
            command_registry.register_command(branch_command)

        except Exception as e:
            self.logger.error(f"Error registering resume commands: {e}")

    async def handle_resume(self, command: SlashCommand) -> CommandResult:
        """Handle /resume command.

        Args:
            command: Parsed slash command.

        Returns:
            Command execution result.
        """
        try:
            args = command.args or []
            force = False
            if args:
                force = "--force" in args
                args = [arg for arg in args if arg != "--force"]

            if len(args) == 0:
                # Show session selection modal
                return await self._show_conversation_menu()
            elif len(args) == 1:
                # Resume specific session by ID
                session_id = args[0]
                return await self._load_conversation(session_id, force=force)
            elif len(args) >= 2 and args[0].lower() == "search":
                # Search sessions
                query = " ".join(args[1:])
                return await self._search_conversations(query)
            else:
                # Handle filters and other options
                return await self._handle_resume_options(args)

        except Exception as e:
            self.logger.error(f"Error in resume command: {e}")
            return CommandResult(
                success=False,
                message=f"Error resuming conversation: {str(e)}",
                display_type="error",
            )

    async def handle_sessions(self, command: SlashCommand) -> CommandResult:
        """Handle /sessions command.

        Args:
            command: Parsed slash command.

        Returns:
            Command execution result.
        """
        try:
            args = command.args or []

            if len(args) == 0:
                # Show all sessions
                return await self._show_conversation_menu()
            elif args[0].lower() == "search":
                if len(args) > 1:
                    query = " ".join(args[1:])
                    return await self._search_conversations(query)
                else:
                    return CommandResult(
                        success=False,
                        message="Usage: /sessions search <query>",
                        display_type="error",
                    )
            else:
                return CommandResult(
                    success=False,
                    message="Usage: /sessions [search <query>]",
                    display_type="error",
                )

        except Exception as e:
            self.logger.error(f"Error in sessions command: {e}")
            return CommandResult(
                success=False,
                message=f"Error browsing sessions: {str(e)}",
                display_type="error",
            )

    async def handle_branch(self, command: SlashCommand) -> CommandResult:
        """Handle /branch command for branching conversations.

        Creates a new branch from any conversation at any message point.
        Original conversation remains intact, new branch is created.

        Usage:
            /branch                    - Show sessions to branch from
            /branch <session_id>       - Show messages to select branch point
            /branch <session_id> <idx> - Create branch from message at index

        Args:
            command: Parsed slash command.

        Returns:
            Command execution result.
        """
        try:
            args = command.args or []

            if len(args) == 0:
                if not self._ensure_conversation_manager():
                    return CommandResult(
                        success=False,
                        message="Conversation manager not available",
                        display_type="error",
                    )
                # Step 1: Show sessions to branch from (including current)
                return await self._show_branch_session_selector()

            elif len(args) == 1:
                if not self._ensure_conversation_manager():
                    return CommandResult(
                        success=False,
                        message="Conversation manager not available",
                        display_type="error",
                    )
                # Step 2: Show messages from session to select branch point
                session_id = args[0]
                return await self._show_branch_point_selector(session_id)

            elif len(args) >= 2:
                # Step 3: Execute the branch - create new session from branch point
                session_id = args[0]
                self.logger.info(
                    f"[BRANCH] Step 3: Execute branch from session={session_id}"
                )
                try:
                    branch_index = int(args[1])
                except ValueError:
                    self.logger.error(f"[BRANCH] Invalid branch index: {args[1]}")
                    return CommandResult(
                        success=False,
                        message=f"Invalid branch index: {args[1]}. Must be a number.",
                        display_type="error",
                    )

                if session_id == "current" and not self._ensure_conversation_manager():
                    return CommandResult(
                        success=False,
                        message="Conversation manager not available",
                        display_type="error",
                    )
                self.logger.info(f"[BRANCH] Executing branch at index {branch_index}")
                # Create branch and load it
                result = await self._execute_branch_from_session(
                    session_id, branch_index
                )
                self.logger.info(
                    f"[BRANCH] Result: success={result.success}, message={result.message[:50]}..."
                )
                return result

        except Exception as e:
            self.logger.error(f"Error in branch command: {e}")
            return CommandResult(
                success=False,
                message=f"Error branching conversation: {str(e)}",
                display_type="error",
            )

        return CommandResult(
            success=False,
            message="Unexpected branch command state",
            display_type="error",
        )

    async def _branch_saved_session(
        self, session_id: str, branch_index: int
    ) -> Dict[str, Any]:
        event_bus = getattr(self, "event_bus", None)
        state_service = (
            event_bus.get_service("state_service")
            if event_bus is not None and hasattr(event_bus, "get_service")
            else None
        )
        if state_service is None:
            raise ValueError("State service not available -- cannot branch.")

        result = await state_service.branch_conversation(session_id, branch_index)
        if not isinstance(result, dict):
            raise ValueError("Invalid branch response from state service")
        if result.get("error"):
            raise ValueError(str(result["error"]))
        if not result.get("success_message"):
            raise ValueError("Branch response did not include a success message")
        return result

    @staticmethod
    def _branch_message_identity(message: Any) -> tuple[Any, str, Any]:
        """Return the fields shared by the live and saved message records."""
        if isinstance(message, dict):
            role = message.get("role", "")
            content = message.get("content", "")
            metadata = message.get("metadata", {}) or {}
        else:
            role = getattr(message, "role", "")
            content = getattr(message, "content", "")
            metadata = getattr(message, "metadata", {}) or {}
        if role == "system" and metadata.get("system_initialization"):
            return role, "", {"system_initialization": True}  # rendered again while the app runs
        # The app adds other metadata, such as injected_context, to the live record only.
        stable = {key: metadata[key] for key in _MESSAGE_ID_KEYS if key in metadata}
        return role, content_to_text(content), stable

    def _map_live_history_to_saved_messages(
        self, live_history: list[Any], saved_messages: list[dict[str, Any]]
    ) -> list[int]:
        """Map the live history to saved rows only when the ordered match is unique."""
        live_identities = [self._branch_message_identity(message) for message in live_history]
        saved_identities = [
            self._branch_message_identity(message) for message in saved_messages
        ]

        earliest: list[int] = []
        saved_index = 0
        for identity in live_identities:
            while (
                saved_index < len(saved_identities)
                and saved_identities[saved_index] != identity
            ):
                saved_index += 1
            if saved_index == len(saved_identities):
                raise ValueError(
                    "Could not confirm a saved message identity for the live conversation"
                )
            earliest.append(saved_index)
            saved_index += 1

        latest = [0] * len(live_identities)
        saved_index = len(saved_identities) - 1
        for live_index in range(len(live_identities) - 1, -1, -1):
            identity = live_identities[live_index]
            while saved_index >= 0 and saved_identities[saved_index] != identity:
                saved_index -= 1
            if saved_index < 0:
                raise ValueError(
                    "Could not confirm a saved message identity for the live conversation"
                )
            latest[live_index] = saved_index
            saved_index -= 1

        if earliest != latest:
            raise ValueError(
                "Could not uniquely match live messages to the saved conversation"
            )
        return earliest

    async def _branch_current_session(self, branch_index: int) -> Dict[str, Any]:
        """Save the active transcript, then branch it through the saved-session path."""
        if bool(getattr(self.llm_service, "is_processing", False)):
            raise ValueError("Cannot branch while a conversation turn is running.")

        manager = self.conversation_manager
        history = getattr(self.llm_service, "conversation_history", None)
        if manager is None or not isinstance(history, list):
            raise ValueError("No current conversation available")
        if isinstance(branch_index, bool) or not isinstance(branch_index, int):
            raise ValueError("Invalid branch index. The index must be a number.")
        if branch_index < 0 or branch_index >= len(history):
            raise ValueError(
                f"Invalid index. Must be 0-{len(history) - 1}."
            )

        source_session_id = getattr(manager, "current_session_id", None)
        if not isinstance(source_session_id, str) or not source_session_id:
            raise ValueError("Cannot confirm the current conversation session id")

        manager_messages = getattr(manager, "messages", None)
        if not isinstance(manager_messages, list) or not all(
            isinstance(message, dict) for message in manager_messages
        ):
            raise ValueError("Cannot confirm the saved conversation messages")

        live_to_saved = self._map_live_history_to_saved_messages(
            history, manager_messages
        )
        message_content_overrides: dict[str, Any] = {}
        for live_index, saved_index in enumerate(live_to_saved):
            message_uuid = manager_messages[saved_index].get("uuid")
            if not isinstance(message_uuid, str) or not message_uuid:
                raise ValueError("Cannot confirm a saved message identity")
            live_message = history[live_index]
            content = (
                live_message.get("content", "")
                if isinstance(live_message, dict)
                else getattr(live_message, "content", "")
            )
            message_content_overrides[message_uuid] = deepcopy(content)

        conversation_logger = getattr(manager, "conversation_logger", None) or getattr(
            self, "conversation_logger", None
        )
        logger_session_id = getattr(conversation_logger, "session_id", None)
        if logger_session_id and logger_session_id != source_session_id:
            raise ValueError("Cannot confirm the live conversation session identity")

        save_session = getattr(manager, "save_session", None)
        try:
            saved = callable(save_session) and save_session(
                source_session_id,
                message_content_overrides=message_content_overrides,
            )
        except Exception as exc:
            raise ValueError(
                "Could not save the current conversation; the branch was not started."
            ) from exc
        if saved is not True:
            raise ValueError(
                "Could not save the current conversation; the branch was not started."
            )

        try:
            session_file = manager.conversations_dir / f"{source_session_id}.jsonl"
            saved_data = json.loads(session_file.read_text(encoding="utf-8"))
            persisted_messages = saved_data.get("messages")
            if not isinstance(persisted_messages, list):
                raise ValueError("saved transcript has no message list")
            if len(persisted_messages) != len(manager_messages):
                raise ValueError("saved transcript message count changed")
            for live_index, saved_index in enumerate(live_to_saved):
                persisted_message = persisted_messages[saved_index]
                expected_uuid = manager_messages[saved_index].get("uuid")
                if (
                    not isinstance(persisted_message, dict)
                    or persisted_message.get("uuid") != expected_uuid
                    or self._branch_message_identity(persisted_message)
                    != self._branch_message_identity(history[live_index])
                ):
                    raise ValueError("saved message identity changed during save")
        except Exception as exc:
            raise ValueError(
                "Could not confirm the saved conversation; the branch was not started."
            ) from exc

        return await self._branch_saved_session(
            source_session_id, live_to_saved[branch_index]
        )

    async def _execute_branch_from_session(
        self, session_id: str, branch_index: int
    ) -> CommandResult:
        """Execute branch operation - create new session from branch point and load it.

        Args:
            session_id: Source session to branch from (or "current" for active conversation).
            branch_index: Index to branch from (inclusive).

        Returns:
            Command result.
        """
        try:
            if session_id == "current":
                result = await self._branch_current_session(branch_index)
            else:
                result = await self._branch_saved_session(session_id, branch_index)
            from kollabor.llm.session_resume import resume_display_sequence

            coordinator = getattr(
                getattr(self, "renderer", None), "message_coordinator", None
            )
            if coordinator is not None:
                sequence = (
                    self._current_branch_display_sequence(
                        branch_index, result["success_message"]
                    )
                    if session_id == "current"
                    else resume_display_sequence(result)
                )
                coordinator.display_message_sequence(sequence)
            return CommandResult(
                success=True,
                message=result["success_message"],
                display_type="success",
            )

        except Exception as e:
            self.logger.error(f"Error executing branch: {e}")
            return CommandResult(
                success=False,
                message=f"Error executing branch: {str(e)}",
                display_type="error",
            )

    async def _show_branch_session_selector(self) -> CommandResult:
        """Show modal to select a session to branch from."""
        session_items = []

        # Add current conversation as first option if it has messages
        current_msg_count = 0
        current_messages: List[Any] = []
        if self.llm_service and hasattr(self.llm_service, "conversation_history"):
            current_messages = self.llm_service.conversation_history or []
            current_msg_count = len(current_messages)

        if current_msg_count >= 2:
            # Get first user message for preview
            first_user_msg = ""
            for msg in current_messages:
                role = msg.role if hasattr(msg, "role") else msg.get("role", "")
                metadata = (
                    msg.metadata if hasattr(msg, "metadata") else msg.get("metadata", {})
                ) or {}
                content = (
                    msg.content if hasattr(msg, "content") else msg.get("content", "")
                )
                if role == "user" and content and not metadata.get("hidden"):
                    if not isinstance(content, str):
                        content = "[image or structured content]"
                    first_user_msg = content[:45].split("\n")[0]
                    if len(content) > 45:
                        first_user_msg += "..."
                    break

            session_items.append(
                {
                    "id": "current",
                    "title": f"[*CURRENT*] {first_user_msg or 'Active conversation'}",
                    "subtitle": f"{current_msg_count} msgs | this session",
                    "metadata": {"session_id": "current"},
                    "action": "branch_select_session",
                }
            )

        # Add saved conversations
        conversations = await self.discover_conversations(limit=20)

        for conv in conversations:
            time_str = (
                conv.created_time.strftime("%m/%d %H:%M")
                if conv.created_time
                else "Unknown"
            )

            # Get user's actual request - skip system prompts and preambles
            user_request = ""
            skip_patterns = [
                "kollabor",
                "system prompt",
                "you are",
                "assistant",
                "as an ai",
            ]
            if conv.preview_messages:
                for msg in conv.preview_messages:
                    role = msg.get("role", "")
                    content = msg.get("content", "")
                    if role == "system" or not content:
                        continue
                    content_lower = content.lower()[:50]
                    if any(p in content_lower for p in skip_patterns):
                        continue
                    if role == "user" and content:
                        user_request = content
                        break

            # Extract meaningful first line
            first_line = ""
            if user_request:
                for line in user_request.split("\n"):
                    line = line.strip()
                    if line and len(line) > 3:
                        first_line = line[:60] + ("..." if len(line) > 60 else "")
                        break
            first_line = first_line or "No preview"

            # Extract session name
            session_name = ""
            if conv.session_id and "-" in conv.session_id:
                session_name = strip_session_decorations(conv.session_id)

            # Clean subtitle with session name
            subtitle_parts = []
            if session_name:
                subtitle_parts.append(session_name)
            subtitle_parts.append(f"{conv.message_count} msgs")
            if conv.git_branch and conv.git_branch not in ["-", "unknown"]:
                subtitle_parts.append(conv.git_branch)

            session_items.append(
                {
                    "id": conv.session_id,
                    "title": f"[{time_str}] {first_line}",
                    "subtitle": " | ".join(subtitle_parts),
                    "metadata": {"session_id": conv.session_id},
                    "action": "branch_select_session",
                }
            )

        if not session_items:
            return CommandResult(
                success=False,
                message="No conversations found to branch from. Start a conversation first.",
                display_type="info",
            )

        modal_definition = {
            "title": "Branch From Session",
            "footer": "Up/Down navigate | Enter select | Esc cancel",
            # Width is dynamic (terminal_width - 2)
            "height": 20,
            "sections": [
                {
                    "title": f"Select session to branch ({len(session_items)} available)",
                    "type": "session_list",
                    "sessions": session_items,
                }
            ],
        }

        return CommandResult(
            success=True,
            message="Select a session to branch from",
            display_type="modal",
            ui_config=UIConfig(
                type="modal",
                title=str(modal_definition["title"]),
                modal_config=modal_definition,
            ),
        )

    async def _show_branch_point_selector(self, session_id: str) -> CommandResult:
        """Show modal to select branch point message."""
        messages = []

        # Handle current conversation
        if session_id == "current":
            if self.llm_service and hasattr(self.llm_service, "conversation_history"):
                current_messages = self.llm_service.conversation_history
                for i, msg in enumerate(current_messages or []):
                    role = (
                        msg.role if hasattr(msg, "role") else msg.get("role", "unknown")
                    )
                    metadata = (
                        msg.metadata
                        if hasattr(msg, "metadata")
                        else msg.get("metadata", {})
                    ) or {}
                    if metadata.get("hidden"):
                        continue
                    content = (
                        msg.content
                        if hasattr(msg, "content")
                        else msg.get("content", "")
                    )
                    if not isinstance(content, str):
                        content = "[image or structured content]"
                    preview = content[:50].replace("\n", " ")
                    if len(content) > 50:
                        preview += "..."
                    messages.append(
                        {
                            "index": i,
                            "role": role,
                            "preview": preview,
                            "timestamp": None,
                        }
                    )
            title_text = "Current Session"
        else:
            # Get messages from saved session
            assert self.conversation_manager is not None
            messages = self.conversation_manager.get_session_messages(session_id)
            # Format title - extract readable part from session_id (e.g., "2512301235-shadow-rise" -> "shadow-rise")
            stripped = strip_session_decorations(session_id)
            title_text = stripped if stripped != session_id else session_id[:12]

        if not messages:
            return CommandResult(
                success=False,
                message=f"No messages found in session: {session_id}",
                display_type="error",
            )

        # Deduplicate consecutive messages with same role and content
        deduped_messages = []
        prev_role = None
        prev_content = None
        for msg in messages:
            role = msg.get("role", "")
            content = msg.get("preview", "")[:50]  # Compare first 50 chars
            if role == prev_role and content == prev_content:
                continue  # Skip duplicate
            deduped_messages.append(msg)
            prev_role = role
            prev_content = content

        # Build message selector - skip system messages from display
        message_items = []
        for msg in deduped_messages:
            role = msg["role"]
            preview = msg["preview"]

            # Skip system prompt messages from selection (can't meaningfully branch from them)
            if role == "system":
                continue

            # Role indicators and labels
            if role == "user":
                role_indicator = "YOU:"
                role_label = "user"
            else:
                role_indicator = "AI:"
                role_label = "assistant"

            # Clean up preview
            clean_preview = preview.strip()[:55]
            if len(preview) > 55:
                clean_preview += "..."

            # Format timestamp if available
            ts = msg.get("timestamp")
            time_str = ts[11:16] if ts and len(ts) > 16 else ""  # Just HH:MM

            message_items.append(
                {
                    "id": str(msg["index"]),
                    "title": f"[{msg['index']}] {role_indicator} {clean_preview}",
                    "subtitle": f"{role_label}{' | ' + time_str if time_str else ''}",
                    "metadata": {
                        "session_id": session_id,
                        "message_index": msg["index"],
                    },
                    "action": "branch_execute",
                    "exit_mode": "minimal",  # Plugin will display content after modal exit
                }
            )

        modal_definition = {
            "title": f"Branch Point: {title_text}",
            "footer": "Up/Down navigate | Enter branch here | Esc cancel",
            # Width is dynamic (terminal_width - 2)
            "height": 20,
            "sections": [
                {
                    "title": f"Select message to branch from ({len(message_items)} messages)",
                    "type": "session_list",
                    "sessions": message_items,
                }
            ],
        }

        return CommandResult(
            success=True,
            message="Select branch point",
            display_type="modal",
            ui_config=UIConfig(
                type="modal",
                title=str(modal_definition["title"]),
                modal_config=modal_definition,
            ),
        )

    async def discover_conversations(
        self, limit: Optional[int] = None
    ) -> List[ConversationMetadata]:
        """Discover available conversations.

        Args:
            limit: Maximum number of conversations to return

        Returns:
            List of conversation metadata
        """
        if limit is None:
            limit = (
                self.config.get("plugins.resume_conversation.max_conversations", 50)
                if self.config
                else 50
            )
        conversations: List[ConversationMetadata] = []

        try:
            if not self.conversation_logger:
                self.logger.warning("Conversation logger not available")
                return conversations

            # Get sessions from conversation logger
            sessions = self.conversation_logger.list_sessions()
            title_sessions = []
            for session_data in sessions:
                if len(title_sessions) >= limit:
                    break
                message_count = (
                    session_data.get("message_count", 0)
                    if isinstance(session_data, dict)
                    else 0
                )
                if isinstance(message_count, int) and message_count > 2:
                    try:
                        self._fallback_session_title(session_data)
                    except Exception:
                        continue
                    title_sessions.append(session_data)
            titles_by_session = dict(
                zip(
                    (id(session) for session in title_sessions),
                    await self._generate_session_titles(title_sessions),
                )
            )

            for session_data in sessions:
                # Stop if we have enough conversations
                if len(conversations) >= limit:
                    break

                try:
                    # Filter out sessions with 2 or fewer messages
                    message_count = session_data.get("message_count", 0)
                    if message_count <= 2:
                        continue

                    # Strip 'session_' prefix if present for compatibility with conversation_manager
                    raw_session_id = session_data.get("session_id", "")
                    session_id = (
                        raw_session_id.replace("session_", "")
                        if raw_session_id.startswith("session_")
                        else raw_session_id
                    )

                    metadata = ConversationMetadata(
                        file_path=session_data.get("file_path", ""),
                        session_id=session_id,
                        title=titles_by_session.get(
                            id(session_data),
                            self._fallback_session_title(session_data),
                        ),
                        message_count=message_count,
                        created_time=self._parse_datetime(
                            session_data.get("start_time")
                        ),
                        modified_time=self._parse_datetime(
                            session_data.get("end_time")
                        ),
                        last_message_preview=session_data.get("preview_messages", [{}])[
                            0
                        ].get("content", ""),
                        topics=session_data.get("topics", []),
                        file_id=self._generate_file_id(
                            session_data.get("session_id", "")
                        ),
                        working_directory=session_data.get(
                            "working_directory", "unknown"
                        ),
                        git_branch=session_data.get("git_branch", "unknown"),
                        duration=session_data.get("duration"),
                        size_bytes=session_data.get("size_bytes", 0),
                        preview_messages=session_data.get("preview_messages", []),
                    )
                    conversations.append(metadata)

                except Exception as e:
                    self.logger.warning(f"Failed to process session: {e}")
                    continue

        except Exception as e:
            self.logger.error(f"Failed to discover conversations: {e}")

        return conversations

    async def _show_conversation_menu(self) -> CommandResult:
        """Show interactive conversation selection menu.

        Returns:
            Command result with modal UI.
        """
        try:
            conversations = await self.discover_conversations()

            if not conversations:
                msg = (
                    "No saved conversations found.\n\n"
                    "Tip: Use /save to save current conversations for future resumption."
                )
                return CommandResult(success=False, message=msg, display_type="info")

            # Build modal definition
            modal_definition = self._build_conversation_modal(conversations)

            return CommandResult(
                success=True,
                message="Select a conversation to resume",
                ui_config=UIConfig(
                    type="modal",
                    title=modal_definition["title"],
                    width=modal_definition.get("width"),
                    height=(
                        int(modal_definition["height"])
                        if modal_definition.get("height")
                        else 0
                    ),
                    modal_config=modal_definition,
                ),
                display_type="modal",
            )

        except Exception as e:
            self.logger.error(f"Error showing conversation menu: {e}")
            return CommandResult(
                success=False,
                message=f"Error loading conversations: {str(e)}",
                display_type="error",
            )

    async def _search_conversations(self, query: str) -> CommandResult:
        """Search conversations by content.

        Args:
            query: Search query

        Returns:
            Command result with search modal.
        """
        try:
            if not self.conversation_logger:
                return CommandResult(
                    success=False,
                    message="Conversation search not available",
                    display_type="error",
                )

            sessions = self.conversation_logger.search_sessions(query)

            if not sessions:
                return CommandResult(
                    success=False,
                    message=f"No conversations found matching: {query}",
                    display_type="info",
                )

            # Convert to conversation metadata
            search_sessions = []
            for session_data in sessions[:20]:
                try:
                    self._fallback_session_title(session_data)
                except Exception:
                    continue
                search_sessions.append(session_data)
            titles = await self._generate_session_titles(search_sessions)
            conversations = []
            for session_data, title in zip(search_sessions, titles):
                # Strip 'session_' prefix if present for compatibility with conversation_manager
                raw_session_id = session_data.get("session_id", "")
                session_id = (
                    raw_session_id.replace("session_", "")
                    if raw_session_id.startswith("session_")
                    else raw_session_id
                )

                metadata = ConversationMetadata(
                    file_path=session_data.get("file_path", ""),
                    session_id=session_id,
                    title=title,
                    message_count=session_data.get("message_count", 0),
                    created_time=self._parse_datetime(session_data.get("start_time")),
                    modified_time=self._parse_datetime(session_data.get("end_time")),
                    last_message_preview=session_data.get("preview_messages", [{}])[
                        0
                    ].get("content", ""),
                    topics=session_data.get("topics", []),
                    file_id=self._generate_file_id(session_data.get("session_id", "")),
                    working_directory=session_data.get("working_directory", "unknown"),
                    git_branch=session_data.get("git_branch", "unknown"),
                    duration=session_data.get("duration"),
                    size_bytes=session_data.get("size_bytes", 0),
                    preview_messages=session_data.get("preview_messages", []),
                    search_relevance=session_data.get("search_relevance"),
                )
                conversations.append(metadata)

            # Build search modal
            modal_definition = self._build_search_modal(conversations, query)

            return CommandResult(
                success=True,
                message=f"Found {len(conversations)} conversations matching: {query}",
                ui_config=UIConfig(
                    type="modal",
                    title=modal_definition["title"],
                    width=modal_definition.get("width"),
                    height=(
                        int(modal_definition["height"])
                        if modal_definition.get("height")
                        else 0
                    ),
                    modal_config=modal_definition,
                ),
                display_type="modal",
            )

        except Exception as e:
            self.logger.error(f"Error searching conversations: {e}")
            return CommandResult(
                success=False,
                message=f"Error searching conversations: {str(e)}",
                display_type="error",
            )

    def _get_conversation_manager(self):
        """Get or create conversation manager instance.

        Returns:
            Conversation manager instance or None.
        """
        # Return existing if available
        if self.conversation_manager:
            return self.conversation_manager

        # Try to create one
        try:
            from kollabor_ai import ConversationManager
            from kollabor_config.config_utils import get_conversations_dir

            # Use a basic config if no manager available
            class BasicConfig:
                def get(self, key, default=None):
                    return default

            config = BasicConfig()
            conversations_dir = get_conversations_dir()
            conversations_dir.mkdir(parents=True, exist_ok=True)

            self.conversation_manager = ConversationManager(config)
            return self.conversation_manager
        except Exception as e:
            self.logger.warning(f"Could not create conversation manager: {e}")
            return None

    def _ensure_conversation_manager(self) -> bool:
        """Ensure conversation manager is available. Returns True if available."""
        if not self.conversation_manager:
            self.conversation_manager = self._get_conversation_manager()
        return self.conversation_manager is not None

    def _replace_conversation_history(self, new_messages: list) -> None:
        """Replace the LLM service's conversation history in place.

        Preserves the list object's identity by using list.clear() +
        list.extend() instead of assigning a new list. This matters
        because QueueProcessor, SessionManager, and the hub plugin
        all hold references to llm_service.conversation_history from
        their __init__. A new list assignment would leave them
        pointing at a stale empty list and break mid-session injection.

        Bug caught by the phase 4.5 inventory: /resume, /branch, and
        /load-and-display all did `conversation_history = loaded_messages`
        which silently desynced the 176+ call sites that cached a
        reference. This helper is the canonical primitive; every path
        that resets history should go through it.

        If llm_service is missing or its conversation_history isn't a
        mutable list (e.g. a tuple in a test fixture), this falls
        back to direct assignment so tests don't crash -- but log a
        warning because that path can't preserve identity.
        """
        if not self.llm_service:
            return
        history = getattr(self.llm_service, "conversation_history", None)
        if (
            history is None
            or not hasattr(history, "clear")
            or not hasattr(history, "extend")
        ):
            self.logger.warning(
                "conversation_history is not a mutable list; "
                "falling back to direct assignment (list identity lost)"
            )
            self.llm_service.conversation_history = new_messages
            return
        history.clear()
        history.extend(new_messages)

    def _prepare_session_display(self, header: str, success_msg: str) -> list:
        """Prepare session messages for display. Loads into llm_service but returns messages instead of displaying.

        Args:
            header: Header message
            success_msg: Success message

        Returns:
            List of display message tuples, or empty list on failure
        """
        if not self.llm_service:
            self.logger.warning("llm_service not available")
            return []

        assert self.conversation_manager is not None
        raw_messages = self.conversation_manager.messages
        self.logger.info(f"[SESSION] raw_messages count: {len(raw_messages)}")

        from kollabor_events.data_models import ConversationMessage

        loaded_messages = []
        display_messages: List[tuple] = [("system", header, {})]

        from kollabor_ai.response_channels import turn_display_texts

        for msg, shown in zip(raw_messages, turn_display_texts(raw_messages)):
            role = msg.get("role", "user")
            content = msg.get("content", "")
            reasoning = (msg.get("metadata") or {}).get("provider_reasoning")
            loaded_messages.append(
                ConversationMessage(
                    role=role,
                    content=content,
                    metadata={"provider_reasoning": reasoning} if reasoning else {},
                )
            )

            if role in ("user", "assistant") and shown != "":
                visible = content if shown is None else shown
                display_messages.append((role, visible, {}))

        # In-place replace preserves list identity; see
        # _replace_conversation_history docstring for the bug history.
        self._replace_conversation_history(loaded_messages)

        if hasattr(self.llm_service, "session_stats"):
            self.llm_service.session_stats["messages"] = len(loaded_messages)

        display_messages.append(("system", success_msg, {}))
        return display_messages

    async def _load_and_display_session(
        self, header: str, success_msg: str
    ) -> CommandResult:
        """Load session into llm_service and display in UI.

        Reads messages from self.conversation_manager.messages (must be populated first).
        Used by both resume and branch after they load/create the session.

        Args:
            header: Header message for the display
            success_msg: Success message to show at end

        Returns:
            CommandResult (always success with empty message, or error)
        """
        if not self.llm_service:
            return CommandResult(
                success=False, message="LLM service not available", display_type="error"
            )

        assert self.conversation_manager is not None
        raw_messages = self.conversation_manager.messages
        self.logger.info(f"[SESSION] raw_messages count: {len(raw_messages)}")

        from kollabor_events.data_models import ConversationMessage

        loaded_messages = []
        messages_for_display = [{"role": "system", "content": header}]

        from kollabor_ai.response_channels import turn_display_texts

        for msg, shown in zip(raw_messages, turn_display_texts(raw_messages)):
            role = msg.get("role", "user")
            content = msg.get("content", "")
            reasoning = (msg.get("metadata") or {}).get("provider_reasoning")
            loaded_messages.append(
                ConversationMessage(
                    role=role,
                    content=content,
                    metadata={"provider_reasoning": reasoning} if reasoning else {},
                )
            )

            if role in ("user", "assistant") and shown != "":
                visible = content if shown is None else shown
                messages_for_display.append({"role": role, "content": visible})

        # In-place replace preserves list identity; see
        # _replace_conversation_history docstring for the bug history.
        self._replace_conversation_history(loaded_messages)

        if hasattr(self.llm_service, "session_stats"):
            self.llm_service.session_stats["messages"] = len(loaded_messages)

        # Add success message
        messages_for_display.append({"role": "system", "content": success_msg})

        # Use ADD_MESSAGE event for unified display with loading
        from kollabor_events.models import EventType

        assert self.event_bus is not None
        await self.event_bus.emit_with_hooks(
            EventType.ADD_MESSAGE,
            {
                "messages": messages_for_display,
                "options": {
                    "show_loading": True,
                    "loading_message": "Loading conversation...",
                    "log_messages": False,  # Already logged
                    "add_to_history": False,  # Already loaded above
                    "display_messages": True,
                },
            },
            "resume_plugin",
        )

        return CommandResult(success=True, message="", display_type="success")

    async def _load_conversation(
        self, session_id: str, force: bool = False
    ) -> CommandResult:
        """Load specific conversation by session ID into a new session.

        Phase 4.5 step 7: routes entirely through state_service. The
        daemon owns conversation_manager and llm_service.conversation_history;
        this handler is thin -- it calls state.resume_conversation and
        renders the returned metadata. Works identically in local and
        attach mode because state_service has the same interface on
        both sides.
        """
        # Route through the shared daemon-resume path (also used by the
        # conversations browsers) so there is one source of truth for
        # "resume this session + render it".
        from kollabor.llm.session_resume import resume_session_id

        outcome = await resume_session_id(self.event_bus, self.renderer, session_id)
        if not outcome.success:
            return CommandResult(
                success=False,
                message=outcome.error or "Failed to resume session",
                display_type="error",
            )
        return CommandResult(success=True, message="", display_type="success")

    async def _handle_resume_options(self, args: List[str]) -> CommandResult:
        """Handle additional resume options and filters.

        Args:
            args: Command arguments

        Returns:
            Command result.
        """
        # Parse filters like --today, --week, --limit N
        filters: Dict[str, Any] = {}
        limit = 20

        i = 0
        while i < len(args):
            arg = args[i]

            if arg == "--today":
                from datetime import date

                filters["date"] = date.today().isoformat()
            elif arg == "--week":
                from datetime import date, timedelta

                filters["date_range"] = (
                    (date.today() - timedelta(days=7)).isoformat(),
                    date.today().isoformat(),
                )
            elif arg == "--limit" and i + 1 < len(args):
                try:
                    limit = int(args[i + 1])
                    i += 1
                except ValueError:
                    pass
            elif arg.startswith("--"):
                return CommandResult(
                    success=False,
                    message=f"Unknown option: {arg}",
                    display_type="error",
                )

            i += 1

        # Apply filters
        conversations = await self.discover_conversations(limit)

        # Filter conversations based on criteria
        filtered_conversations = []
        for conv in conversations:
            include = True

            if "date" in filters:
                if (
                    conv.created_time
                    and conv.created_time.date().isoformat() != filters["date"]
                ):
                    include = False

            if "date_range" in filters:
                start_date, end_date = filters["date_range"]
                if conv.created_time:
                    conv_date = conv.created_time.date().isoformat()
                    if not (start_date <= conv_date <= end_date):
                        include = False

            if include:
                filtered_conversations.append(conv)

        if not filtered_conversations:
            return CommandResult(
                success=False,
                message="No conversations found matching the specified criteria",
                display_type="info",
            )

        # Build filtered modal
        modal_definition = self._build_filtered_modal(filtered_conversations, filters)

        return CommandResult(
            success=True,
            message=f"Showing {len(filtered_conversations)} filtered conversations",
            ui_config=UIConfig(
                type="modal",
                title=modal_definition.get("title", "Conversations"),
                width=modal_definition.get("width"),
                height=(
                    int(modal_definition["height"])
                    if modal_definition.get("height")
                    else None
                ),
                modal_config=modal_definition,
            ),
            display_type="modal",
        )

    def _build_conversation_modal(
        self, conversations: List[ConversationMetadata]
    ) -> Dict[str, Any]:
        """Build conversation selection modal definition.

        Args:
            conversations: List of conversations

        Returns:
            Modal definition dictionary.
        """
        preview_length = (
            self.config.get("plugins.resume_conversation.preview_length", 80)
            if self.config
            else 80
        )
        session_items = []
        for conv in conversations:
            # Format time for display
            time_str = "Unknown"
            if conv.created_time:
                time_str = conv.created_time.strftime("%m/%d %H:%M")

            # Create preview
            preview = conv.last_message_preview[:preview_length]
            if len(conv.last_message_preview) > preview_length:
                preview += "..."

            # Get user's actual request (skip system prompts and preambles)
            user_request = ""
            skip_patterns = [
                "kollabor system prompt",
                "system prompt",
                "you are",
                "assistant",
                "as an ai",
            ]
            if conv.preview_messages:
                for msg in conv.preview_messages:
                    role = msg.get("role", "")
                    content = msg.get("content", "")
                    # Skip system messages
                    if role == "system":
                        continue
                    if role == "user" and content:
                        # Skip if content looks like a system prompt preamble
                        content_lower = content.lower()[:50]
                        if any(pattern in content_lower for pattern in skip_patterns):
                            continue
                        user_request = content
                        break
                    if role == "assistant" and content and not user_request:
                        # Use assistant response if no user message found
                        user_request = f"[AI] {content}"
                        break

            # Extract meaningful first line
            first_line = ""
            if user_request:
                # Get first non-empty line
                for line in user_request.split("\n"):
                    line = line.strip()
                    if line and len(line) > 3:
                        first_line = line[:60]
                        if len(line) > 60:
                            first_line += "..."
                        break
            first_line = first_line or "No preview"

            # Extract session name from session_id (e.g., "2601241708-wolf-blade" -> "wolf-blade")
            session_name = ""
            if conv.session_id and "-" in conv.session_id:
                session_name = strip_session_decorations(conv.session_id)

            # Cleaner subtitle format with session name
            subtitle_parts = []
            if session_name:
                subtitle_parts.append(session_name)
            subtitle_parts.append(f"{conv.message_count} msgs")
            if conv.duration and conv.duration != "?":
                subtitle_parts.append(conv.duration)
            if conv.git_branch and conv.git_branch not in ["-", "unknown"]:
                subtitle_parts.append(conv.git_branch)

            session_items.append(
                {
                    "id": conv.session_id,
                    "title": f"[{time_str}] {first_line}",
                    "subtitle": " | ".join(subtitle_parts),
                    "preview": preview,
                    "action": "resume_session",
                    "exit_mode": "minimal",  # Plugin will display content after modal exit
                    "metadata": {
                        "session_id": conv.session_id,
                        "file_id": conv.file_id,
                        "working_directory": conv.working_directory,
                        "git_branch": conv.git_branch,
                        "topics": conv.topics,
                    },
                }
            )

        return {
            "title": "Resume Conversation",
            "footer": "↑↓ navigate • Enter select • Tab search • F filter • Esc exit",
            # Width is dynamic (terminal_width - 2)
            "height": 20,
            "sections": [
                {
                    "title": f"Recent Conversations ({len(conversations)} available)",
                    "type": "session_list",
                    "sessions": session_items,
                }
            ],
            "actions": [
                {"key": "Enter", "label": "Resume", "action": "select"},
                {"key": "Tab", "label": "Search", "action": "search"},
                {"key": "F", "label": "Filter", "action": "filter"},
                {"key": "Escape", "label": "Cancel", "action": "cancel"},
            ],
        }

    def _build_search_modal(
        self, conversations: List[ConversationMetadata], query: str
    ) -> Dict[str, Any]:
        """Build search results modal definition.

        Args:
            conversations: Search results
            query: Search query

        Returns:
            Modal definition dictionary.
        """
        session_items = []
        for conv in conversations:
            # Format time for display
            time_str = "Unknown"
            if conv.created_time:
                time_str = conv.created_time.strftime("%m/%d %H:%M")

            # Get user's actual request - skip system prompts and preambles
            user_request = ""
            skip_patterns = [
                "kollabor",
                "system prompt",
                "you are",
                "assistant",
                "as an ai",
            ]
            if conv.preview_messages:
                for msg in conv.preview_messages:
                    role = msg.get("role", "")
                    content = msg.get("content", "")
                    if role == "system" or not content:
                        continue
                    content_lower = content.lower()[:50]
                    if any(p in content_lower for p in skip_patterns):
                        continue
                    if role == "user" and content:
                        user_request = content
                        break

            # Extract meaningful first line
            first_line = ""
            if user_request:
                for line in user_request.split("\n"):
                    line = line.strip()
                    if line and len(line) > 3:
                        first_line = line[:50] + ("..." if len(line) > 50 else "")
                        break
            first_line = first_line or "No preview"

            # Extract session name
            session_name = ""
            if conv.session_id and "-" in conv.session_id:
                session_name = strip_session_decorations(conv.session_id)

            # Relevance score if available
            relevance_text = (
                f" [{conv.search_relevance:.0%}]" if conv.search_relevance else ""
            )

            # Clean subtitle with session name
            subtitle_parts = []
            if session_name:
                subtitle_parts.append(session_name)
            subtitle_parts.append(f"{conv.message_count} msgs")
            if conv.duration and conv.duration != "?":
                subtitle_parts.append(conv.duration)
            if conv.git_branch and conv.git_branch not in ["-", "unknown"]:
                subtitle_parts.append(conv.git_branch)

            session_items.append(
                {
                    "id": conv.session_id,
                    "title": f"[{time_str}] {first_line}{relevance_text}",
                    "subtitle": " | ".join(subtitle_parts),
                    "preview": conv.last_message_preview[:80],
                    "action": "resume_session",
                    "metadata": {
                        "session_id": conv.session_id,
                        "file_id": conv.file_id,
                        "search_relevance": conv.search_relevance,
                    },
                }
            )

        return {
            "title": f"Search Results: {query}",
            "footer": "↑↓ navigate • Enter select • Esc back",
            # Width is dynamic (terminal_width - 2)
            "height": 20,
            "sections": [
                {
                    "title": f"Found {len(conversations)} conversations",
                    "type": "session_list",
                    "sessions": session_items,
                }
            ],
            "actions": [
                {"key": "Enter", "label": "Resume", "action": "select"},
                {"key": "Escape", "label": "Back", "action": "cancel"},
            ],
        }

    def _build_filtered_modal(
        self, conversations: List[ConversationMetadata], filters: Dict
    ) -> Dict[str, Any]:
        """Build filtered results modal definition.

        Args:
            conversations: Filtered conversations
            filters: Applied filters

        Returns:
            Modal definition dictionary.
        """
        filter_desc = []
        if "date" in filters:
            filter_desc.append(f"Date: {filters['date']}")
        if "date_range" in filters:
            start, end = filters["date_range"]
            filter_desc.append(f"Date: {start} to {end}")

        filter_text = " • ".join(filter_desc) if filter_desc else "Filtered"

        session_items = []
        for conv in conversations:
            # Format time for display
            time_str = "Unknown"
            if conv.created_time:
                time_str = conv.created_time.strftime("%m/%d %H:%M")

            # Get user's actual request - skip system prompts and preambles
            user_request = ""
            skip_patterns = [
                "kollabor",
                "system prompt",
                "you are",
                "assistant",
                "as an ai",
            ]
            if conv.preview_messages:
                for msg in conv.preview_messages:
                    role = msg.get("role", "")
                    content = msg.get("content", "")
                    if role == "system" or not content:
                        continue
                    content_lower = content.lower()[:50]
                    if any(p in content_lower for p in skip_patterns):
                        continue
                    if role == "user" and content:
                        user_request = content
                        break

            # Extract meaningful first line
            first_line = ""
            if user_request:
                for line in user_request.split("\n"):
                    line = line.strip()
                    if line and len(line) > 3:
                        first_line = line[:60] + ("..." if len(line) > 60 else "")
                        break
            first_line = first_line or "No preview"

            # Extract session name
            session_name = ""
            if conv.session_id and "-" in conv.session_id:
                session_name = strip_session_decorations(conv.session_id)

            # Clean subtitle with session name
            subtitle_parts = []
            if session_name:
                subtitle_parts.append(session_name)
            subtitle_parts.append(f"{conv.message_count} msgs")
            if conv.duration and conv.duration != "?":
                subtitle_parts.append(conv.duration)
            if conv.git_branch and conv.git_branch not in ["-", "unknown"]:
                subtitle_parts.append(conv.git_branch)

            session_items.append(
                {
                    "id": conv.session_id,
                    "title": f"[{time_str}] {first_line}",
                    "subtitle": " | ".join(subtitle_parts),
                    "preview": conv.last_message_preview[:80],
                    "action": "resume_session",
                    "metadata": {
                        "session_id": conv.session_id,
                        "file_id": conv.file_id,
                    },
                }
            )

        return {
            "title": f"Filtered Conversations ({filter_text})",
            "footer": "↑↓ navigate • Enter select • Esc back",
            # Width is dynamic (terminal_width - 2)
            "height": 20,
            "sections": [
                {
                    "title": f"Showing {len(conversations)} conversations",
                    "type": "session_list",
                    "sessions": session_items,
                }
            ],
            "actions": [
                {"key": "Enter", "label": "Resume", "action": "select"},
                {"key": "Escape", "label": "Back", "action": "cancel"},
            ],
        }

    def _fallback_session_title(self, session_data: Dict) -> str:
        topics = session_data.get("topics", [])
        working_dir = session_data.get("working_directory", "unknown")
        project_name = (
            PureWindowsPath(working_dir).name
            if working_dir != "unknown"
            else "Unknown Project"
        )
        if topics:
            main_topic = topics[0].replace("_", " ").title()
            return f"{main_topic} - {project_name}"
        return f"Conversation - {project_name}"

    async def _generate_session_title(self, session_data: Dict) -> str:
        """Generate a descriptive title with the Utility job's Profile."""
        return (await self._generate_session_titles([session_data]))[0]

    async def _generate_session_titles(self, sessions: List[Dict]) -> List[str]:
        """Generate titles in small batches to keep resume browsing responsive."""
        titles = [self._fallback_session_title(session) for session in sessions]
        if not sessions:
            return titles

        profile_manager = getattr(self.llm_service, "profile_manager", None)
        if not self.config or profile_manager is None:
            return titles

        try:
            from kollabor_ai.jobs import get_jobs
            from kollabor_ai.jobs import resolve as resolve_job
            from kollabor_ai.providers.registry import (
                ProviderRegistry,
                create_config_from_profile,
            )

            utility_is_set = bool(get_jobs(self.config)["utility"].use)
            jobs = (
                (("utility", False), ("utility", True), ("default", False))
                if utility_is_set
                else (("default", False),)
            )
            candidates = []
            for job, fallback in jobs:
                try:
                    loadout = resolve_job(
                        self.config, profile_manager, job, fallback=fallback
                    )
                    if loadout is None:
                        continue
                    profile = profile_manager.get_profile(loadout.provider_profile)
                    if profile is None:
                        continue
                    profile_data = dict(profile.to_dict())
                    profile_data["model"] = loadout.model
                    if loadout.temperature is not None:
                        profile_data["temperature"] = loadout.temperature
                    if loadout.effort:
                        profile_data["effort"] = loadout.effort
                    if loadout.max_tokens is not None:
                        profile_data["max_tokens"] = loadout.max_tokens
                    candidates.append((job.title(), profile_data))
                except Exception:
                    self.logger.warning(
                        "Could not load the %s session title Profile",
                        job.title(),
                        exc_info=True,
                    )

            for start in range(0, len(sessions), 10):
                batch = sessions[start : start + 10]
                title_messages = [
                    {
                        "role": "user",
                        "content": self._session_title_prompt(batch),
                    }
                ]
                for label, profile_data in candidates:
                    try:
                        provider_config = create_config_from_profile(profile_data)
                        provider = await ProviderRegistry.get_provider(provider_config)
                        response = await provider.call(messages=title_messages)
                        if hasattr(response, "get_text_content"):
                            response_text = response.get_text_content()
                        elif isinstance(response, str):
                            response_text = response
                        elif response is None:
                            response_text = ""
                        else:
                            response_text = str(response)
                        if response_text is None:
                            response_text = ""
                        batch_titles = self._parse_session_titles(
                            response_text, len(batch)
                        )
                        if batch_titles is not None:
                            titles[start : start + len(batch)] = batch_titles
                            break
                    except Exception:
                        self.logger.warning(
                            "%s session title Profile failed; trying the next Profile",
                            label,
                            exc_info=True,
                        )
        except Exception:
            self.logger.warning(
                "Could not generate a session title with the Utility job",
                exc_info=True,
            )
        return titles

    def _session_title_prompt(self, sessions: List[Dict]) -> str:
        entries = []
        for index, session_data in enumerate(sessions, start=1):
            topics = session_data.get("topics", [])
            working_dir = session_data.get("working_directory", "unknown")
            project_name = (
                PureWindowsPath(working_dir).name
                if working_dir != "unknown"
                else "Unknown Project"
            )
            previews = session_data.get("preview_messages", [])
            preview_text = "\n".join(
                str(item.get("content", ""))[:500]
                for item in previews[:4]
                if isinstance(item, dict) and item.get("content")
            )
            entries.append(
                f"{index}. Project: {project_name}\n"
                f"Topics: {', '.join(str(topic) for topic in topics[:8])}\n"
                f"Messages: {preview_text}"
            )
        return (
            f"Give each of these {len(sessions)} conversations a short title of at most 8 words. "
            "Return only a JSON array of strings, one title per conversation in order.\n\n"
            + "\n\n".join(entries)
        )

    @staticmethod
    def _parse_session_titles(response: str, expected: int) -> Optional[List[str]]:
        try:
            parsed = json.loads(response)
        except (TypeError, json.JSONDecodeError):
            if expected != 1 or str(response).lstrip().startswith(("[", "{")):
                return None
            parsed = [response]
        if expected == 1 and isinstance(parsed, str):
            parsed = [parsed]
        if not isinstance(parsed, list) or len(parsed) != expected:
            return None
        if any(not isinstance(title, str) for title in parsed):
            return None
        titles = [" ".join(title.strip().split()).strip('"\'') for title in parsed]
        if any(not title for title in titles):
            return None
        return [title[:120] for title in titles]

    def _generate_file_id(self, session_id: str) -> str:
        """Generate short file ID for display.

        Args:
            session_id: Full session ID

        Returns:
            Short file ID
        """
        # Simple hash to generate a consistent short ID
        hash_val = hash(session_id) % 100000
        return f"#{hash_val:05d}"

    def _parse_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse datetime string.

        Args:
            dt_str: Datetime string

        Returns:
            Parsed datetime or None
        """
        if not dt_str:
            return None

        try:
            from datetime import datetime

            # Handle ISO format with Z
            if dt_str.endswith("Z"):
                dt_str = dt_str.replace("Z", "+00:00")
            return datetime.fromisoformat(dt_str)
        except (ValueError, TypeError):
            return None

    async def shutdown(self) -> None:
        """Shutdown the plugin and cleanup resources."""
        try:
            self.logger.info("Resume conversation plugin shutdown completed")
        except Exception as e:
            self.logger.error(f"Error shutting down resume conversation plugin: {e}")

    @staticmethod
    def get_default_config() -> Dict[str, Any]:
        """Get default configuration for resume conversation plugin.

        Returns:
            Default configuration dictionary.
        """
        return {
            "plugins": {
                "resume_conversation": {
                    "enabled": True,
                    "max_conversations": 50,
                    "preview_length": 80,
                    "auto_save_current": True,
                    "confirm_load": True,
                    "session_retention_days": 30,
                }
            }
        }

    @staticmethod
    def get_config_widgets() -> Dict[str, Any]:
        """Get configuration widgets for this plugin.

        Returns:
            Widget section definition for the config modal.
        """
        return {
            "title": "Resume Conversation",
            "widgets": [
                {
                    "type": "checkbox",
                    "label": "Enabled",
                    "config_path": "plugins.resume_conversation.enabled",
                },
                {
                    "type": "slider",
                    "label": "Maximum conversations to show",
                    "config_path": "plugins.resume_conversation.max_conversations",
                    "min_value": 10,
                    "max_value": 200,
                    "step": 10,
                },
                {
                    "type": "slider",
                    "label": "Preview text length in characters",
                    "config_path": "plugins.resume_conversation.preview_length",
                    "min_value": 20,
                    "max_value": 200,
                    "step": 10,
                },
                {
                    "type": "checkbox",
                    "label": "Auto-save Current",
                    "config_path": "plugins.resume_conversation.auto_save_current",
                    "help": "Automatically save current conversation before loading another",
                },
                {
                    "type": "checkbox",
                    "label": "Confirm Load",
                    "config_path": "plugins.resume_conversation.confirm_load",
                    "help": "Ask for confirmation before loading a conversation",
                },
                {
                    "type": "slider",
                    "label": "Days to retain conversation sessions",
                    "config_path": "plugins.resume_conversation.session_retention_days",
                    "min_value": 1,
                    "max_value": 365,
                    "step": 1,
                },
            ],
        }

    async def register_hooks(self) -> None:
        """Register event hooks for the plugin."""
        from kollabor_events.models import EventType, Hook

        hook = Hook(
            name="resume_modal_command",
            plugin_name="resume_conversation",
            event_type=EventType.MODAL_COMMAND_SELECTED,
            priority=10,
            callback=self._handle_modal_command,
        )
        assert self.event_bus is not None
        await self.event_bus.register_hook(hook)

    async def _handle_modal_command(
        self, data: Dict[str, Any], event: Event
    ) -> Dict[str, Any]:
        """Handle modal command selection events.

        Args:
            data: Event data containing command info.
            event: Event object.

        Returns:
            Modified data dict with display_messages or show_modal keys.
        """
        command = data.get("command", {})
        action = command.get("action")

        if action == "resume_session":
            session_id = command.get("session_id") or command.get("metadata", {}).get(
                "session_id"
            )
            if session_id:
                self.logger.info(f"[RESUME] Modal selected session: {session_id}")
                state = self.event_bus.get_service("state_service") if self.event_bus else None
                if state is None:
                    data["display_messages"] = [("system", "[error] State service not available -- cannot resume.", {})]
                else:
                    try:
                        result = await state.resume_conversation(session_id)
                        if not isinstance(result, dict):
                            raise ValueError("invalid resume response")
                    except Exception as exc:
                        data["display_messages"] = [("system", f"[error] Failed to resume: {exc}", {})]
                    else:
                        from kollabor.llm.session_resume import resume_display_sequence

                        # The controller displays this only after leaving the modal.
                        data["display_messages"] = resume_display_sequence(result)

        elif action == "branch_select_session":
            session_id = command.get("session_id") or command.get("metadata", {}).get(
                "session_id"
            )
            if session_id:
                self.logger.info(
                    f"[BRANCH] Modal selected session for branch: {session_id}"
                )
                result = await self._show_branch_point_selector(session_id)
                if result and result.ui_config and result.display_type == "modal":
                    data["show_modal"] = result.ui_config.modal_config

        elif action == "search":
            # Show search options modal
            self.logger.info("[RESUME] Search action triggered")
            data["show_modal"] = {
                "title": "Search Conversations",
                "footer": "Enter select • Esc back",
                # Width is dynamic (terminal_width - 2)
                "height": 12,
                "sections": [
                    {
                        "title": "Search by command",
                        "commands": [
                            {
                                "name": "/resume search <query>",
                                "description": "Search conversation content",
                            },
                            {
                                "name": "/resume search git",
                                "description": "Example: find git-related chats",
                            },
                            {
                                "name": "/resume search modal",
                                "description": "Example: find modal discussions",
                            },
                        ],
                    }
                ],
            }

        elif action == "filter":
            # Show filter options modal
            self.logger.info("[RESUME] Filter action triggered")
            data["show_modal"] = {
                "title": "Filter Conversations",
                "footer": "Enter select • Esc back",
                # Width is dynamic (terminal_width - 2)
                "height": 14,
                "sections": [
                    {
                        "title": "Filter options",
                        "commands": [
                            {
                                "name": "Today's conversations",
                                "description": "Show only today",
                                "action": "filter_today",
                            },
                            {
                                "name": "This week",
                                "description": "Show this week's conversations",
                                "action": "filter_week",
                            },
                            {
                                "name": "Show more",
                                "description": "Show up to 50 conversations",
                                "action": "filter_limit",
                            },
                        ],
                    }
                ],
            }

        elif action == "filter_today":
            self.logger.info("[RESUME] Filter today triggered")
            result = await self._handle_resume_options(["--today"])
            if result and result.ui_config and result.display_type == "modal":
                data["show_modal"] = result.ui_config.modal_config

        elif action == "filter_week":
            self.logger.info("[RESUME] Filter week triggered")
            result = await self._handle_resume_options(["--week"])
            if result and result.ui_config and result.display_type == "modal":
                data["show_modal"] = result.ui_config.modal_config

        elif action == "filter_limit":
            self.logger.info("[RESUME] Filter limit triggered")
            result = await self._handle_resume_options(["--limit", "50"])
            if result and result.ui_config and result.display_type == "modal":
                data["show_modal"] = result.ui_config.modal_config

        elif action == "branch_execute":
            metadata = command.get("metadata", {})
            session_id = metadata.get("session_id")
            message_index = metadata.get("message_index")
            if session_id is not None and message_index is not None:
                self.logger.info(
                    f"[BRANCH] Executing branch: {session_id} at {message_index}"
                )
                try:
                    if session_id == "current":
                        branch_result = await self._execute_branch_from_session(
                            session_id, message_index
                        )
                        if not branch_result.success:
                            raise ValueError(branch_result.message)
                        data["display_messages"] = self._current_branch_display_sequence(
                            message_index, branch_result.message
                        )
                    else:
                        result = await self._branch_saved_session(
                            session_id, message_index
                        )
                        from kollabor.llm.session_resume import resume_display_sequence

                        # The controller displays this only after leaving the modal.
                        data["display_messages"] = resume_display_sequence(result)
                except Exception as exc:
                    data["display_messages"] = [
                        ("system", f"[error] Failed to branch: {exc}", {})
                    ]

        return data

    def _current_branch_display_sequence(
        self, branch_index: int, success_message: str
    ) -> List[tuple]:
        """Format the active branch for display without exposing hidden metadata."""
        from kollabor_ai.response_channels import turn_display_texts

        history = self.llm_service.conversation_history
        messages = []
        for message in history:
            if isinstance(message, dict):
                messages.append(message)
            else:
                messages.append(
                    {
                        "role": getattr(message, "role", "user"),
                        "content": getattr(message, "content", ""),
                        "metadata": getattr(message, "metadata", {}) or {},
                    }
                )

        display = [("system", f"--- Branched at message {branch_index} ---", {})]
        for message, shown in zip(messages, turn_display_texts(messages)):
            if (message.get("metadata") or {}).get("hidden"):
                continue
            role = message.get("role", "user")
            content = message.get("content", "")
            if role not in ("user", "assistant") or shown == "":
                continue
            visible = content if shown is None else shown
            if isinstance(visible, str):
                display.append((role, visible, {}))
        display.append(("system", success_message, {}))
        return display
