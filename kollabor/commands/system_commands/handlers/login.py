"""Login command handler for OAuth authentication.

Provides /login command with subcommands:
  /login openai   - Authenticate via OpenAI OAuth device code flow
  /login status   - Show current OAuth authentication status
  /login logout   - Clear stored OAuth tokens
"""

import logging
import time

from kollabor_events.models import (
    CommandCategory,
    CommandDefinition,
    CommandMode,
    CommandResult,
    SlashCommand,
    SubcommandInfo,
)

from ..base import BaseCommandHandler

logger = logging.getLogger(__name__)


class LoginCommandHandler(BaseCommandHandler):
    """Handles /login command for OAuth authentication."""

    MODAL_ACTIONS: set[str] = set()

    def __init__(
        self,
        command_registry,
        event_bus,
        profile_manager=None,
        llm_service=None,
    ):
        super().__init__(command_registry, event_bus)
        self.profile_manager = profile_manager
        self._llm_service_override = llm_service

    @property
    def llm_service(self):
        if self._llm_service_override is not None:
            return self._llm_service_override
        return self.event_bus.get_service("llm_service")

    @property
    def renderer(self):
        return self.event_bus.get_service("renderer")

    def register_commands(self) -> None:
        """Register /login command."""
        login_command = CommandDefinition(
            name="login",
            description="OAuth login for LLM providers",
            handler=self.handle_login,
            plugin_name="system",
            category=CommandCategory.SYSTEM,
            mode=CommandMode.INSTANT,
            aliases=["auth", "oauth"],
            icon="[KEY]",
            subcommands=[
                SubcommandInfo(
                    "openai", "", "Login with OpenAI (ChatGPT account)", terminal_only=True
                ),
                SubcommandInfo("status", "", "Show authentication status"),
                SubcommandInfo("logout", "", "Clear stored tokens"),
            ],
        )
        self.command_registry.register_command(login_command)

    async def handle_login(self, command: SlashCommand) -> CommandResult:
        """Handle /login command."""
        if not command.args:
            return CommandResult(
                success=False,
                message=(
                    "usage: /login <subcommand>\n"
                    "  openai   login with OpenAI (ChatGPT account)\n"
                    "  status   show authentication status\n"
                    "  logout   clear stored tokens"
                ),
                display_type="info",
            )

        subcommand = command.args[0].lower()

        if subcommand == "openai":
            return await self._login_openai()
        elif subcommand == "status":
            return await self._show_status()
        elif subcommand == "logout":
            return await self._logout()
        else:
            return CommandResult(
                success=False,
                message=f"Unknown subcommand: {subcommand}. Use: openai, status, logout",
                display_type="error",
            )

    async def _login_openai(self) -> CommandResult:
        """Run OpenAI OAuth device code flow via LoginAltView."""
        try:
            from plugins.altview.login_altview import LoginAltView

            altview = LoginAltView()

            # Get the stack manager from event bus
            stack_mgr = self.event_bus.get_service("altview_stack_manager")
            if not stack_mgr:
                # Lazy-create via AltViewStackManager if not yet initialized
                try:
                    from kollabor_tui.altview.stack_manager import (
                        AltViewStackManager,
                    )

                    renderer = self.renderer
                    stack_mgr = AltViewStackManager(self.event_bus, renderer)
                    self.event_bus.register_service("altview_stack_manager", stack_mgr)
                except Exception as e:
                    logger.error("Failed to create AltView stack manager: %s", e)
                    return CommandResult(
                        success=False,
                        message=f"Login UI unavailable: {e}",
                        display_type="error",
                    )

            # push() blocks until the user exits or the flow completes.
            # reuse=False: login is one-shot -- run this fresh view (we read
            # its result_* below), not a cached one from a prior /login.
            await stack_mgr.push(altview, "login-openai", reuse=False)

            # Read result from the altview
            if altview.result_error:
                if altview.result_error in ("cancelled by user", "cancelled"):
                    return CommandResult(
                        success=False,
                        message="login cancelled",
                        display_type="info",
                    )
                return CommandResult(
                    success=False,
                    message=f"OpenAI login failed: {altview.result_error}",
                    display_type="error",
                )

            tokens = altview.result_tokens
            if not tokens:
                return CommandResult(
                    success=False,
                    message="OpenAI login failed: no tokens received",
                    display_type="error",
                )

            available_models = altview.result_models
            model = altview.result_best_model

            # Whether the user opted to make this the saved default (asked in
            # the login view's confirm stage). Read before the profile block
            # so it is always defined for the result message below.
            make_default = bool(getattr(altview, "result_make_default", False))

            profile_name = "openai-oauth"
            not_saved = ""
            if self.profile_manager:
                from kollabor_ai.oauth.profile import save_openai_oauth_profile

                try:
                    save_openai_oauth_profile(self.profile_manager, tokens, model)
                except RuntimeError as exc:
                    # The login view has stored the sign-in, so it counts; only the model is not there on the next launch.
                    not_saved = f"\n  saved:   no ({exc}; the next launch can use another model)"

                # Switch through StateService when available. In attach mode
                # this is an RPC to the daemon, which owns the real provider,
                # conversation, and status state. Calling the client's local
                # LLMService here only changes a shadow profile and leaves the
                # daemon on the previous provider. In local mode the same
                # StateService call is an in-process LocalStateService.
                state_service = self.event_bus.get_service("state_service")
                if state_service is not None and hasattr(
                    state_service, "set_active_profile"
                ):
                    await state_service.set_active_profile(
                        profile_name, persist=make_default, model=model
                    )
                else:
                    llm = self.llm_service
                    if llm and hasattr(llm, "switch_profile"):
                        switched = await llm.switch_profile(
                            profile_name, persist=make_default
                        )
                        if switched is False:
                            raise RuntimeError(
                                f"runtime could not activate profile {profile_name!r}"
                            )
                    else:
                        self.profile_manager.set_active_profile(
                            profile_name, persist=make_default
                        )

            expires_str = _format_expiry(tokens.expires_at)
            models_note = ""
            if available_models:
                models_note = f"\n  available: {', '.join(available_models)}"

            default_note = (
                "  default: yes (active on next launch)"
                if make_default
                else "  default: no (active this session only, run /llm to change)"
            )

            return CommandResult(
                success=True,
                message=(
                    f"logged in via OpenAI OAuth\n"
                    f"  profile: openai-oauth\n"
                    f"  model:   {model}\n"
                    f"  endpoint: chatgpt.com/backend-api/codex\n"
                    f"  expires: {expires_str}\n"
                    f"{default_note}"
                    f"{not_saved}"
                    f"{models_note}"
                ),
                display_type="success",
            )

        except Exception as e:
            logger.error("OpenAI OAuth login failed: %s", e)
            return CommandResult(
                success=False,
                message=f"OpenAI login failed: {e}",
                display_type="error",
            )

    async def _show_status(self) -> CommandResult:
        """Show current OAuth authentication status."""
        try:
            from kollabor_ai.oauth import OAuthTokenStorage

            storage = OAuthTokenStorage()
            lines = []

            # Check OpenAI
            tokens = await storage.load_tokens("openai", auto_refresh=False)
            if tokens:
                if tokens.shared_by:
                    # A shared login has one refresher; it never refreshes on use.
                    refresher = await self._login_refresher()
                    status = f"shared, refreshed by {refresher}" if refresher else "shared"
                elif tokens.is_expired:
                    status = "expired (will auto-refresh on next use)"
                else:
                    expires_str = _format_expiry(tokens.expires_at)
                    status = f"authenticated (expires {expires_str})"
                lines.append(f"  chatgpt: {status}")
            else:
                lines.append("  chatgpt: not authenticated")

            if not lines:
                lines.append("  no providers authenticated")

            return CommandResult(
                success=True,
                message="oauth status:\n" + "\n".join(lines),
                display_type="info",
            )

        except ImportError:
            return CommandResult(
                success=False,
                message="OAuth module not available",
                display_type="error",
            )
        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Failed to check status: {e}",
                display_type="error",
            )

    async def _login_refresher(self) -> str:
        """The device that refreshes a shared login, or "" when nobody here knows."""
        try:
            state = self.event_bus.get_service("state_service")
            snapshot = await state.hub_connect_snapshot()
            return str(snapshot.get("login_refreshed_by") or "")
        except Exception:
            return ""

    async def _logout(self) -> CommandResult:
        """Clear stored OAuth tokens."""
        try:
            from kollabor_ai.oauth import OAuthTokenStorage

            storage = OAuthTokenStorage()
            login = await storage.read_login("openai")
            cleared = await storage.logout("openai")
            message = "Logged out on this computer."
            if login is not None and login.shared_by:
                message += (
                    " The other devices keep the ChatGPT login; to end it everywhere, "
                    "log out of all devices at chatgpt.com."
                )
            if cleared and self.profile_manager:
                # Deactivate oauth profile if active
                if self.profile_manager.active_profile_name == "openai-oauth":
                    self.profile_manager.set_active_profile("default")
            return CommandResult(
                success=True,
                message=message if cleared else "no ChatGPT login to remove",
                display_type="success" if cleared else "info",
            )

        except Exception as e:
            return CommandResult(
                success=False,
                message=f"Logout failed: {e}",
                display_type="error",
            )


def _format_expiry(expires_at: float) -> str:
    """Format expiry timestamp as human-readable relative time."""
    remaining = expires_at - time.time()
    if remaining <= 0:
        return "expired"
    elif remaining < 3600:
        return f"{int(remaining / 60)}m"
    elif remaining < 86400:
        return f"{remaining / 3600:.1f}h"
    else:
        return f"{remaining / 86400:.1f}d"
