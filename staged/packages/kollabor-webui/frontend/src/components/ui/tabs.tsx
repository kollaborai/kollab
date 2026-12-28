"use client"

import * as React from "react"
import { Tabs as TabsPrimitive } from "radix-ui"

import { cn } from "@/lib/utils"

/** Moves the focus along a row of tabs or radio buttons during the key event itself (`onKeyDown` of an item).
 * Radix does it in a timer after the event, so on a busy computer the next key still goes to the old item and is lost.
 * A column, a row from right to left and a row with an end (`loop={false}`) stay with Radix. */
export function moveFocusAtOnce(event: React.KeyboardEvent<HTMLElement>) {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
  const row = event.currentTarget.closest('[role="tablist"], [role="radiogroup"]')
  if (!row || row.matches('[aria-orientation="vertical"], [data-loop="false"], [dir="rtl"], [dir="rtl"] *')) return
  const items = [...row.querySelectorAll<HTMLElement>(':is([role="tab"], [role="radio"]):not(:disabled, [data-disabled])')]
  const from = event.target as HTMLElement
  const at = items.indexOf(from)
  const others = [...items.slice(at + 1), ...items.slice(0, at)]
  const order = ({
    ArrowRight: others, ArrowLeft: [...others].reverse(), Home: items, End: [...items].reverse(),
  } as Record<string, HTMLElement[]>)[event.key]
  if (at < 0 || !order) return
  event.preventDefault() // Radix leaves the key alone then
  for (const item of order) {
    if (item !== from) item.focus()
    if (item === from || document.activeElement !== from) return // a hidden one takes no focus; then try the one after it
  }
}

function Tabs({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Root>) {
  return (
    <TabsPrimitive.Root
      data-slot="tabs"
      className={cn("flex flex-col gap-2", className)}
      {...props}
    />
  )
}

function TabsList({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.List>) {
  return (
    <TabsPrimitive.List
      data-slot="tabs-list"
      data-loop={props.loop}
      className={cn(
        "inline-flex min-h-9 w-fit items-center justify-center gap-1 text-muted-foreground pointer-coarse:min-h-11",
        className
      )}
      {...props}
    />
  )
}

function TabsTrigger({
  className,
  onKeyDown,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
      onKeyDown={(event) => {
        onKeyDown?.(event)
        moveFocusAtOnce(event)
      }}
      className={cn(
        "inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 border-b-2 border-transparent px-3 py-1 text-sm font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground/80 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50 data-[state=active]:border-highlight data-[state=active]:text-highlight pointer-coarse:min-h-11 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        className
      )}
      {...props}
    />
  )
}

function TabsContent({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      data-slot="tabs-content"
      className={cn("flex-1 outline-none", className)}
      {...props}
    />
  )
}

export { Tabs, TabsList, TabsTrigger, TabsContent }
