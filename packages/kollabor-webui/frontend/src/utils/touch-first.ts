/** Whether a finger is the main pointer. There, focus in a text field opens the on-screen keyboard over the page (#3653). */
export const touchFirst = (): boolean => globalThis.matchMedia?.("(pointer: coarse)").matches ?? false;
