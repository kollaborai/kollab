"use client"

import * as React from "react"
import { Tabs as TabsPrimitive } from "radix-ui"

import { cn } from "@/lib/utils"

/** Moves the focus along a row of tabs or radio buttons during the key event itself (`onKeyDownCapture` of the row).
 * Radix does it in a timer after the event, so on a busy computer the next key still goes to the old item and is lost.
 * A column, a row from right to left and a row with an end (`loop={false}`) stay with Radix. */
export function moveFocusAtOnce(event: React.KeyboardEvent<HTMLElement>) {
  if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
  if (event.currentTarget.matches('[aria-orientation="vertical"], [dir="rtl"], [dir="rtl"] *')) return
  const items = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]:enabled, [role="radio"]:enabled')]
  const at = items.indexOf(event.target as HTMLElement)
  const to = ({ ArrowLeft: at - 1, ArrowRight: (at + 1) % items.length, Home: 0, End: -1 } as Record<string, number>)[event.key]
  if (at < 0 || to === undefined) return
  event.preventDefault() // Radix leaves the key alone then
  items.at(to)?.focus()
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
      onKeyDownCapture={props.loop === false ? undefined : moveFocusAtOnce}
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
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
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
