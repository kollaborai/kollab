import os from "node:os";

/** What no store picture may show: the word demo, a private path, and this computer's or its owner's name. */
export function refuse(text, names = [os.userInfo().username, os.hostname().split(".")[0]]) {
  const banned = [/\bdemo/i, /\/Users\/\S*|\/home\/\S*/, ...names.map((name) => new RegExp(`\\b${name}\\b`, "i"))];
  for (const one of banned) {
    const found = text.match(one);
    if (found) throw new Error(`A store picture would show "${found[0]}"`);
  }
}
