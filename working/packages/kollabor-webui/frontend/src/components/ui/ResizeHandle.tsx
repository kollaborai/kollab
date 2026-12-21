import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { cn } from "@/lib/utils";

type ResizeHandleProps = {
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
  onCommit?: (value: number) => void;
  onReset?: () => void;
  step?: number;
  className?: string;
};

type Drag = { startX: number; startValue: number; latest: number };

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.round(value)));
}

/** A keyboard- and pointer-operable vertical divider for resizable columns. */
export function ResizeHandle({
  label,
  value,
  min,
  max,
  onChange,
  onCommit,
  onReset,
  step = 8,
  className,
}: ResizeHandleProps) {
  const [dragging, setDragging] = useState(false);
  const drag = useRef<Drag | null>(null);

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // Capture is best-effort; pointer events still work while over the handle.
    }
    drag.current = { startX: event.clientX, startValue: value, latest: value };
    setDragging(true);
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    const next = clamp(drag.current.startValue + event.clientX - drag.current.startX, min, max);
    drag.current.latest = next;
    onChange(next);
  };

  const endDrag = () => {
    const current = drag.current;
    if (!current) return;
    drag.current = null;
    setDragging(false);
    onCommit?.(current.latest);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Enter" && onReset) {
      event.preventDefault();
      onReset();
      return;
    }
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const next = clamp(value + (event.key === "ArrowRight" ? step : -step), min, max);
    onChange(next);
    onCommit?.(next);
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-keyshortcuts={onReset ? "ArrowLeft ArrowRight Enter" : "ArrowLeft ArrowRight"}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onDoubleClick={onReset}
      onKeyDown={onKeyDown}
      className={cn(
        "absolute inset-y-0 -right-2 z-10 w-2 cursor-col-resize touch-none select-none outline-none hover:bg-muted focus-visible:bg-muted",
        dragging && "bg-muted",
        className,
      )}
    />
  );
}
