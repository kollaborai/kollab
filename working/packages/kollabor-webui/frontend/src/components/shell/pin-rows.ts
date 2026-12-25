// Presets flow as pins come and go. A deliberate drop saves the length of
// each row in the same order as the pins, including temporarily hidden keys.
export type PinLayout = "auto" | 2 | 3 | 4 | number[];

export function readPinLayout(value: unknown, count: number): PinLayout {
  if (value === 2 || value === 3 || value === 4) return value;
  if (Array.isArray(value) && value.length && value.every((n) => Number.isInteger(n) && n >= 1 && n <= 4)
    && value.reduce((sum, n) => sum + n, 0) === count) return value;
  return "auto";
}

export function pinRows(pins: string[], layout: PinLayout): string[][] {
  const rows: string[][] = [];
  for (let i = 0; i < pins.length;) {
    const width = Array.isArray(layout) ? layout[rows.length] ?? 3
      : layout === "auto" ? (pins.length === 4 ? 2 : 3) : layout;
    rows.push(pins.slice(i, i + width));
    i += width;
  }
  return rows;
}

// The edges join a row. The space underneath makes a new one. A full row
// carries its last member forward, preserving order and every other break.
export function moveToRow(rows: string[][], key: string, anchor: string, edge: "before" | "after" | "below") {
  const index = rows.findIndex((row) => row.includes(anchor));
  if (index < 0 || (anchor === key && edge !== "below")) return rows;
  const next = rows.map((row) => row.filter((item) => item !== key));
  if (edge === "below") {
    next.splice(index + 1, 0, [key]);
  } else {
    const row = next[index];
    row.splice(row.indexOf(anchor) + Number(edge === "after"), 0, key);
    for (let i = index; next[i].length > 4; i++) {
      (next[i + 1] ??= []).unshift(next[i].pop()!);
    }
  }
  return next.filter((row) => row.length);
}

/** Menu pin, unpin and primary actions keep custom row breaks intact. */
export function resizeRows(pins: string[], layout: PinLayout, key: string, index: number | null): PinLayout {
  if (!Array.isArray(layout)) return layout;
  if (index === null) {
    const lengths = pinRows(pins, layout).map((row) => row.length - Number(row.includes(key))).filter(Boolean);
    return lengths.length ? lengths : "auto";
  }
  if (pins.includes(key)) return layout;
  const lengths = [...layout];
  if (lengths[lengths.length - 1] < 4) lengths[lengths.length - 1]++;
  else lengths.push(1);
  return lengths;
}
