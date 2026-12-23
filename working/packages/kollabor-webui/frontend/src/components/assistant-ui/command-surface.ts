import type { SlashCommand } from "@/api";

/** The commands the web palette offers: a terminal-only command is left out. */
export function webPaletteCommands(commands: readonly SlashCommand[]): SlashCommand[] {
  return commands.filter((command) => command.surfaces !== "terminal");
}

/** The dim text on the right of a palette row: aliases, then the screen the command opens. */
export function commandSecondary(command: SlashCommand): string | undefined {
  const parts = [
    ...(command.aliases?.filter(Boolean).map((alias) => `/${alias}`) ?? []),
    ...(command.screen ? [command.screen] : []),
  ];
  return parts.length > 0 ? parts.join(" · ") : undefined;
}
