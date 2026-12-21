import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** A filled icon that shows an on/off choice by itself, with no tile behind it: green when on, gray when off. */
export const onOffIcon = (on: boolean) => (on ? "text-highlight" : "text-muted-foreground");
