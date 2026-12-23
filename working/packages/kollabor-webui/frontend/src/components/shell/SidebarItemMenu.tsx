import type { ComponentProps } from "react";
import { MoreFilled, TrashFilled } from "@aliimam/icons";
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuSeparator, ContextMenuTrigger } from "@/components/ui/context-menu";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { SidebarMenuAction, SidebarMenuItem } from "@/components/ui/sidebar";

type Action = { label: string; onSelect: () => void };

export function SidebarItemMenu({ name, items, remove, pin, showOnHover = true, children, ...props }: ComponentProps<typeof SidebarMenuItem> & {
  name: string;
  items: (Action & { Icon: typeof MoreFilled })[];
  remove?: Action & { disabled?: boolean };
  pin?: boolean;
  showOnHover?: boolean;
}) {
  return (
    <ContextMenu>
      <ContextMenuTrigger asChild>
        <SidebarMenuItem {...props}>
          {children}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <SidebarMenuAction className={pin ? "dock-pin-action" : "dock-row-action"} showOnHover={showOnHover} aria-label={`Actions for ${name}`}>
                <MoreFilled />
              </SidebarMenuAction>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              {items.map(({ label, Icon, onSelect }) => (
                <DropdownMenuItem key={label} onSelect={onSelect}><Icon />{label}</DropdownMenuItem>
              ))}
              {remove ? <><DropdownMenuSeparator /><DropdownMenuItem variant="destructive" disabled={remove.disabled} onSelect={remove.onSelect}><TrashFilled />{remove.label}</DropdownMenuItem></> : null}
            </DropdownMenuContent>
          </DropdownMenu>
        </SidebarMenuItem>
      </ContextMenuTrigger>
      <ContextMenuContent className="w-52">
        {items.map(({ label, Icon, onSelect }) => (
          <ContextMenuItem key={label} onSelect={onSelect}><Icon />{label}</ContextMenuItem>
        ))}
        {remove ? <><ContextMenuSeparator /><ContextMenuItem variant="destructive" disabled={remove.disabled} onSelect={remove.onSelect}><TrashFilled />{remove.label}</ContextMenuItem></> : null}
      </ContextMenuContent>
    </ContextMenu>
  );
}
