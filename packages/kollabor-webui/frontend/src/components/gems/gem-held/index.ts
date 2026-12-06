import { heldMagnifier } from "./searching.ts";
import { heldCommunicator } from "./messaging.ts";
import { heldSalute } from "./task-salute.ts";
import { heldClipboard } from "./task-clipboard.ts";

/** The four activity-held visuals, each joined to its activity and painter. */
export const HELD_VISUALS = {
  searching: heldMagnifier,
  messaging: heldCommunicator,
  taskSalute: heldSalute,
  taskClipboard: heldClipboard,
};
