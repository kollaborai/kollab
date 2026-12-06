import { heldMagnifier } from "./searching";
import { heldCommunicator } from "./messaging";
import { heldSalute } from "./task-salute";
import { heldClipboard } from "./task-clipboard";

/** The four activity-held visuals, each joined to its activity and painter. */
export const HELD_VISUALS = {
  searching: heldMagnifier,
  messaging: heldCommunicator,
  taskSalute: heldSalute,
  taskClipboard: heldClipboard,
};
