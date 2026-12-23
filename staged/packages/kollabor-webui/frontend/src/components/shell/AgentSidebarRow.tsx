import { Children, cloneElement, createContext, isValidElement, useContext, useEffect, useRef, useState, type CSSProperties, type ReactElement, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Draggable, Droppable, type DraggableProvided, type DraggableStateSnapshot } from "@hello-pangea/dnd";
import { EyeSlashFilled, Setting4Filled, StarFilled, StarSlashFilled, MessageAddFilled, Setting2Filled } from "@aliimam/icons";
import { SidebarMenu } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SidebarItemMenu } from "./SidebarItemMenu";
import { pinPlacement, type DockDrop, type DockHit } from "./pin-placement";
import { hiddenAgentTransform, outsideSidebar, sidebarDropAction } from "./sidebar-drag";
import { SidebarDragBoundary } from "./SidebarDragBoundary";
import { cn } from "@/lib/utils";

export type AgentRowDrag = { id: string; index: number; disabled?: boolean };
type AgentSidebarRowProps = {
  name: string;
  children: ReactElement<{ className?: string; disabled?: boolean }>;
  onHide: () => void | Promise<void>;
  onProperties?: () => void;
  onDelete?: () => void;
  onPin?: () => void;
  onPrimary?: () => void;
  onRoom?: () => void;
  onSidebarSettings?: () => void;
  pinned?: boolean;
  pin?: boolean;
  pinPreview?: ReactNode;
  drag: AgentRowDrag;
  busy?: boolean;
};
const DragOutContext = createContext({ outside: false, hiding: new Set<string>() });

function rowById(children: ReactNode, id: string) {
  return Children.toArray(children).find((child): child is ReactElement<AgentSidebarRowProps> =>
    isValidElement<AgentSidebarRowProps>(child) && child.type === AgentSidebarRow && child.props.drag.id === id);
}

/** Each workspace owns its drop zone, so sorting cannot move an agent to another folder/device. */
export function AgentSidebarList({ id, children, onReorder, beginDrag, onDockDrop, shelf }: {
  id: string;
  children: ReactNode;
  onReorder: (key: string, to: number) => void;
  beginDrag: () => () => void;
  onDockDrop?: (key: string, drop: DockDrop) => void;
  shelf?: boolean;
}) {
  const listRef = useRef<HTMLUListElement | null>(null);
  const activeRef = useRef<{
    row: ReactElement<AgentSidebarRowProps> | undefined;
    outside: boolean;
    released: boolean;
    hit?: DockHit;
    grid?: HTMLElement | null;
  } | null>(null);
  const releaseRef = useRef<(() => void) | null>(null);
  const cleanupRef = useRef<(() => void) | null>(null);
  const [outside, setOutside] = useState(false);
  const [hiding, setHiding] = useState(new Set<string>());
  const release = () => {
    cleanupRef.current?.();
    cleanupRef.current = null;
    releaseRef.current?.();
    releaseRef.current = null;
    activeRef.current = null;
    setOutside(false);
  };
  useEffect(() => () => {
    cleanupRef.current?.();
    releaseRef.current?.();
  }, []);

  return (
    <SidebarDragBoundary
      id={id}
      handlers={{
        owns: (key) => Boolean(rowById(children, key)),
        beforeCapture: ({ draggableId, mode }) => {
          release();
          releaseRef.current = beginDrag();
          activeRef.current = { row: rowById(children, draggableId), outside: false, released: false };
          if (mode !== "FLUID") return;
          const sidebar = listRef.current?.closest('[data-sidebar="sidebar"]');
          sidebar?.setAttribute("data-agent-drag", "");
          const row = activeRef.current.row;
          const placement = sidebar && onDockDrop && row?.props.onPin
            ? pinPlacement(sidebar, draggableId.replace(/^pin:/, ""), Boolean(row.props.onRoom)) : null;
          activeRef.current.grid = placement?.grid;
          const move = (event: MouseEvent | TouchEvent) => {
            const active = activeRef.current;
            if (!active || active.released || !sidebar) return;
            const pointer = "touches" in event ? event.touches[0] || event.changedTouches[0] : event;
            if (!pointer) return;
            if (placement) {
              const hit = placement.hit(pointer.clientX, pointer.clientY);
              if (hit?.target !== active.hit?.target) active.hit?.target?.removeAttribute("data-dock-drop");
              if (hit && hit.target !== active.hit?.target) hit.target.dataset.dockDrop = hit.drop.kind;
              active.hit = hit;
            }
            const next = outsideSidebar(pointer.clientX, sidebar.getBoundingClientRect());
            if (next !== active.outside) {
              active.outside = next;
              setOutside(next);
            }
          };
          const end = (event: MouseEvent | TouchEvent) => {
            move(event);
            if (activeRef.current) activeRef.current.released = true;
          };
          const cancel = () => {
            if (activeRef.current) {
              activeRef.current.outside = false;
              activeRef.current.released = true;
            }
            setOutside(false);
          };
          const key = (event: KeyboardEvent) => { if (event.key === "Escape") cancel(); };
          window.addEventListener("mousemove", move, true);
          window.addEventListener("touchmove", move, { capture: true, passive: true });
          window.addEventListener("mouseup", end, true);
          window.addEventListener("touchend", end, true);
          window.addEventListener("touchcancel", cancel, true);
          window.addEventListener("blur", cancel);
          window.addEventListener("keydown", key, true);
          cleanupRef.current = () => {
            activeRef.current?.hit?.target?.removeAttribute("data-dock-drop");
            placement?.clear();
            sidebar?.removeAttribute("data-agent-drag");
            window.removeEventListener("mousemove", move, true);
            window.removeEventListener("touchmove", move, true);
            window.removeEventListener("mouseup", end, true);
            window.removeEventListener("touchend", end, true);
            window.removeEventListener("touchcancel", cancel, true);
            window.removeEventListener("blur", cancel);
            window.removeEventListener("keydown", key, true);
          };
        },
        end: (result, { announce }) => {
          try {
            const hit = activeRef.current?.hit;
            if (hit && onDockDrop && result.reason === "DROP" && result.mode === "FLUID") {
              announce(hit.drop.kind === "room" ? "Opening New Room." : "Updated pinned agents.");
              onDockDrop(result.draggableId.replace(/^pin:/, ""), hit.drop);
              return;
            }
            const action = sidebarDropAction(result, activeRef.current?.outside ?? false);
            const row = rowById(children, result.draggableId);
            if (action?.type === "hide" && row) {
              const key = result.draggableId;
              setHiding((current) => new Set(current).add(key));
              const finish = () => setHiding((current) => {
                const next = new Set(current);
                next.delete(key);
                return next;
              });
              // Keep the gap closed while the engine responds; a failed hide restores the row.
              Promise.resolve().then(row.props.onHide).then(finish, finish);
              announce("Released " + row.props.name + " outside the sidebar. Hidden agents can be restored from Hidden Agents.");
            } else if (result.reason === "DROP" && result.combine && !shelf) {
              // Only a drop on the portrait pairs agents. Dropping on the label sorts as usual.
              const other = rowById(children, result.combine.draggableId);
              if (other) onReorder(result.draggableId, other.props.drag.index);
            } else if (action?.type === "reorder" && (!shelf || result.mode === "SNAP")) {
              onReorder(result.draggableId, action.index);
            }
          } finally {
            release();
          }
        },
      }}
    >
      <DragOutContext.Provider value={{ outside, hiding }}>
        <Droppable
          droppableId={id}
          isCombineEnabled={Boolean(onDockDrop) && !shelf}
          type={id}
          renderClone={(provided, snapshot, rubric) => {
            const row = rowById(children, rubric.draggableId) || activeRef.current?.row;
            const grid = activeRef.current?.grid;
            return row ? <>
              <AgentSidebarItem {...row.props} provided={provided} snapshot={snapshot} />
              {grid && row.props.pinPreview && createPortal(
                <li aria-hidden="true" data-pin-slot className="dock-button dock-pin">{row.props.pinPreview}</li>, grid,
              )}
            </> : null;
          }}
        >
          {(provided, snapshot) => (
            <SidebarMenu className={shelf ? "dock-grid" : undefined}
              style={shelf && snapshot.draggingFromThisWith ? {
                "--lifted-slot": 2 * (rowById(children, snapshot.draggingFromThisWith)?.props.drag.index ?? 0),
              } as CSSProperties : undefined}
              ref={(node) => { listRef.current = node; provided.innerRef(node); }} {...provided.droppableProps}>
              {/* A pin's card sits beyond the other pins. Radix's default hover
                  corridor otherwise keeps the old card open across the row. */}
              <TooltipProvider delayDuration={450} skipDelayDuration={shelf ? 200 : 0} disableHoverableContent={shelf}>
                {children}
              </TooltipProvider>
              {provided.placeholder}
            </SidebarMenu>
          )}
        </Droppable>
      </DragOutContext.Provider>
    </SidebarDragBoundary>
  );
}

/** The same actions work by mouse, keyboard, right-click and phone tap. */
export function AgentSidebarRow(props: AgentSidebarRowProps) {
  return (
    <Draggable draggableId={props.drag.id} index={props.drag.index} isDragDisabled={props.drag.disabled || props.children.props.disabled} disableInteractiveElementBlocking>
      {(provided, snapshot) => <AgentSidebarItem {...props} provided={provided} snapshot={snapshot} />}
    </Draggable>
  );
}

/** The body clone can leave even the mobile sidebar's clipping/transform container. */
function AgentSidebarItem({ name, children, onHide, onProperties, onDelete, onPin, onPrimary, onRoom, onSidebarSettings, pinned, pin, drag, busy, provided, snapshot }: AgentSidebarRowProps & {
  provided: DraggableProvided;
  snapshot: DraggableStateSnapshot;
}) {
  const { outside, hiding } = useContext(DragOutContext);
  const lastTransform = useRef<string | undefined>(undefined);
  if (!snapshot.isDropAnimating) lastTransform.current = provided.draggableProps.style?.transform;
  const poof = outside && snapshot.isDropAnimating;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const duration = reducedMotion ? "1ms" : "220ms";
  const target = poof ? document.querySelector('[data-sidebar-hide-target]')?.getBoundingClientRect() : null;
  const box = provided.draggableProps.style;
  // The list library would animate to a vertical list index, even if the
  // user just dropped into a different grid column or paired two agents.
  const dockLanding = snapshot.isDropAnimating && document.querySelector("[data-dock-drop]");
  const style = poof ? {
    ...box,
    transform: target && box && "left" in box ? hiddenAgentTransform(box, target) : (lastTransform.current || "") + " scale(0.02)",
    opacity: 0,
    transition: "transform " + duration + " cubic-bezier(0.2, 0.8, 0.2, 1), opacity " + (reducedMotion ? "1ms" : "100ms 120ms") + " ease-out",
  } : dockLanding ? { ...box, opacity: 0, transitionDuration: "1ms" } : box;
  const items = [
    ...(onPin ? [{ label: pinned ? "Unpin Agent" : "Pin Agent", Icon: pinned ? StarSlashFilled : StarFilled, onSelect: onPin }] : []),
    ...(onPrimary ? [{ label: "Make Primary", Icon: StarFilled, onSelect: onPrimary }] : []),
    ...(onRoom ? [{ label: "New Room", Icon: MessageAddFilled, onSelect: onRoom }] : []),
    ...(onSidebarSettings ? [{ label: "Sidebar Settings", Icon: Setting2Filled, onSelect: onSidebarSettings }] : []),
    ...(onProperties ? [{ label: "Agent Settings", Icon: Setting4Filled, onSelect: onProperties }] : []),
    { label: "Hide Agent", Icon: EyeSlashFilled, onSelect: onHide },
  ];
  return (
    <SidebarItemMenu name={name} items={items} pin={pin}
      remove={onDelete ? { label: "Delete Session", onSelect: onDelete, disabled: busy } : undefined}
      ref={provided.innerRef}
      {...provided.draggableProps}
      style={pin ? { ...style, order: 2 * drag.index } : style}
      hidden={hiding.has(drag.id)}
      data-dragging={snapshot.isDragging || undefined}
      data-pinned-row={pin || undefined}
      data-sidebar-agent-row
      data-hide-preview={snapshot.isDragging && outside || undefined}
      className={snapshot.isDragging ? "rounded-md bg-sidebar-accent shadow-lg" : undefined}
    >
      {cloneElement(children, {
        ...provided.dragHandleProps,
        // On desktop the hidden menu should not reserve a permanent blank
        // column. Give it room when hover or keyboard focus reveals it.
        className: cn(children.props.className, !pin && "md:pr-2! md:group-hover/menu-item:pr-8! md:group-focus-within/menu-item:pr-8! md:group-has-data-[state=open]/menu-item:pr-8!", provided.dragHandleProps && "cursor-grab", snapshot.isDragging && "cursor-grabbing"),
      })}
      {snapshot.isDragging && outside ? (
        <span role="status" className="pointer-events-none absolute -top-7 left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md bg-popover px-2 py-1 text-xs text-popover-foreground shadow-md">
          Release to hide
        </span>
      ) : null}
    </SidebarItemMenu>
  );
}
