"""The ``/providers`` connection picker command."""

from kollabor_events.models import (
    CommandCategory,
    CommandDefinition,
    CommandMode,
    CommandResult,
    SlashCommand,
    SubcommandInfo,
)

from ..base import BaseCommandHandler


class ProvidersCommandHandler(BaseCommandHandler):
    """Open the configured provider connections picker."""

    MODAL_ACTIONS: set[str] = set()

    def register_commands(self) -> None:
        self.command_registry.register_command(
            CommandDefinition(
                name="providers",
                description="Browse and manage provider connections",
                handler=self.handle_providers,
                plugin_name="system",
                category=CommandCategory.SYSTEM,
                mode=CommandMode.INSTANT,
                icon="[PROV]",
                subcommands=[SubcommandInfo("", "", "Open Providers")],
            )
        )

    async def handle_providers(self, command: SlashCommand) -> CommandResult:
        from plugins.altview.providers_altview import ProvidersAltView

        stack = self.event_bus.get_service("altview_stack_manager")
        if stack is None:
            from kollabor_tui.altview.stack_manager import AltViewStackManager

            stack = AltViewStackManager(
                self.event_bus, self.event_bus.get_service("renderer")
            )
            self.event_bus.register_service("altview_stack_manager", stack)
        view = ProvidersAltView()
        view.set_context(
            profile_manager=self.event_bus.get_service("profile_manager"),
            event_bus=self.event_bus,
        )
        await stack.push(view, "providers", reuse=False)
        if view.result_edit_profile is not None:
            from plugins.altview.add_provider_altview import AddProviderAltView

            editor = AddProviderAltView(existing_profile=view.result_edit_profile)
            editor.set_context(
                profile_manager=self.event_bus.get_service("profile_manager"),
                llm_service=self.event_bus.get_service("llm_service"),
                event_bus=self.event_bus,
            )
            await stack.push(editor, "setup", reuse=False)
            if editor.result_saved:
                return CommandResult(
                    success=True,
                    message=f"Provider '{editor.result_profile_name}' updated.",
                    display_type="success",
                )
            return CommandResult(
                success=False, message="Provider edit cancelled.", display_type="info"
            )
        if getattr(view, "result_add", False):
            from .setup import SetupCommandHandler

            setup = SetupCommandHandler(self.command_registry, self.event_bus)
            return await setup.handle_setup(
                SlashCommand(name="setup", raw_input="/setup")
            )
        return CommandResult(
            success=True, message="Providers closed.", display_type="info"
        )
