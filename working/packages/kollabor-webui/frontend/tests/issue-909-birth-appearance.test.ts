import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { GemAppearance } from "@/api";
import { GEM_LOOK_VOCABULARY } from "@/components/gems/gem-appearance";
import { resolveGemLook } from "@/components/gems/gem-look";

type BirthCase = {
  name: string;
  engine: Record<string, unknown>;
  browser: Record<string, unknown>;
};

type Corpus = {
  version: number;
  cases: BirthCase[];
  browserKeys: { key: string; browser: Record<string, unknown> }[];
};

const corpus = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/gem-birth-appearance.v1.json"), "utf8"),
) as Corpus;

const normalizeBareCoat = (look: Record<string, unknown>) => {
  const normalized = { ...look };
  if (normalized.hair === "none") delete normalized.hair;
  return normalized;
};

describe("versioned gem birth appearance contract", () => {
  it("pins fallback and recorded engine births to each complete corpus appearance", () => {
    expect(corpus.version).toBe(1);
    for (const entry of corpus.cases) {
      expect(resolveGemLook({}, entry.name, GEM_LOOK_VOCABULARY), entry.name).toEqual(entry.browser);
      const appearance: GemAppearance = { born: { [entry.name]: entry.engine } };
      expect(
        normalizeBareCoat(resolveGemLook(appearance, entry.name, GEM_LOOK_VOCABULARY)),
        entry.name,
      ).toEqual(entry.browser);
    }
  });

  it("draws Unicode location keys accepted by the identity key contract", () => {
    for (const entry of corpus.browserKeys) {
      const first = resolveGemLook({}, entry.key, GEM_LOOK_VOCABULARY);
      expect(first, entry.key).toEqual(entry.browser);
      expect(resolveGemLook({}, entry.key, GEM_LOOK_VOCABULARY), entry.key).toEqual(first);
    }
  });
});
