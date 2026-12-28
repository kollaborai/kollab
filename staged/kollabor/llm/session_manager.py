"""Session management for Kollab LLM service.

Handles conversation initialization, session restart, and
conversation context setup. Extracted from LLMService as part of
the llm_service.py decomposition (Phase C).
"""

import logging
from typing import Callable, List, Optional

from kollabor_events.data_models import ConversationMessage

logger = logging.getLogger(__name__)


class SessionManager:
    """Manages conversation session lifecycle.

    Responsibilities:
    - Initialize conversation with system prompt
    - Restart sessions (save current, start fresh)
    - Set dynamic conversation context (version, plugins, provider)
    """

    def __init__(
        self,
        conversation_logger,
        conversation_manager,
        config,
        event_bus,
        api_service,
        prompt_builder,
        session_stats=None,
    ):
        """Initialize the session manager.

        Args:
            conversation_logger: KollaborConversationLogger for persistence
            conversation_manager: ConversationManager for message tracking
            config: ConfigService for reading settings
            event_bus: EventBus for hook registry access
            api_service: APICommunicationService for session ID management
            prompt_builder: SystemPromptBuilder for building system prompts
        """
        self.conversation_logger = conversation_logger
        self.conversation_manager = conversation_manager
        self.config = config
        self.event_bus = event_bus
        self.api_service = api_service
        self.prompt_builder = prompt_builder
        self.session_stats = session_stats if session_stats is not None else {}
        self.conversation_manager.bind_session_stats(self.session_stats)

    async def initialize_conversation(
        self,
        conversation_history: List[ConversationMessage],
        add_message_fn: Callable,
    ) -> Optional[str]:
        """Initialize conversation with project context.

        Args:
            conversation_history: The conversation history list (modified in place)
            add_message_fn: Callback to add messages to conversation

        Returns:
            The parent UUID from logging the initial message, or None on error
        """
        try:
            # Clear any existing history
            conversation_history.clear()

            # Build system prompt synchronously. Running in asyncio.to_thread
            # causes SIGTTIN (suspended tty input) regardless of subprocess
            # isolation (stdin=DEVNULL, start_new_session). The event loop
            # blocks for ~2s during subprocess execution, but the input handler
            # thread still captures keystrokes which render after completion.
            initial_message = self.prompt_builder.build()

            add_message_fn(ConversationMessage(
                role="system", content=initial_message, metadata={"system_initialization": True}
            ))

            # Log initial context message. The conversation is initialized
            # either way; a failed history write only leaves this row out.
            try:
                parent_uuid = await self.conversation_logger.log_user_message(
                    initial_message,
                    user_context={
                        "type": "system_initialization",
                        "project_context_loaded": True,
                    },
                )
            except Exception as exc:
                logger.warning(f"Initial context not written to history: {exc}")
                return None

            logger.info("Conversation initialized with project context")
            return parent_uuid  # type: ignore[no-any-return]

        except Exception as e:
            logger.error(f"Failed to initialize conversation: {e}")
            return None

    def set_conversation_context(self):
        """Set dynamic context on conversation logger before logging start."""
        # Get version
        try:
            from importlib.metadata import version

            app_version = version("kollab")
        except Exception:
            try:
                from pathlib import Path

                pyproject = Path(__file__).parent.parent.parent / "pyproject.toml"
                if pyproject.exists():
                    for line in pyproject.read_text().split("\n"):
                        if line.startswith("version ="):
                            app_version = line.split('"')[1]
                            break
                    else:
                        app_version = "unknown"
                else:
                    app_version = "unknown"
            except Exception:
                app_version = "unknown"

        # Get active plugins from event bus
        active_plugins = []
        if self.event_bus and hasattr(self.event_bus, "registry"):
            try:
                hooks = self.event_bus.registry.get_all_hooks()
                plugin_names = set()
                for hook_list in hooks.values():
                    for hook in hook_list:
                        if hasattr(hook, "__self__"):
                            plugin_names.add(type(hook.__self__).__name__)
                active_plugins = sorted(plugin_names)
            except Exception as e:
                logger.debug(f"Failed to extract plugin names: {e}")

        self.conversation_logger.set_context(app_version, active_plugins)
        self.conversation_logger.set_provider(self.api_service._profile.provider)
