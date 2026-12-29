import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

const styles = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8")

test("editable controls stay at least 16px on touch devices and narrow screens", () => {
  for (const query of ["pointer: coarse", "max-width: 767px"]) {
    const rule = styles.match(new RegExp(`@media \\(${query}\\) \\{([\\s\\S]*?)\\n\\}`))?.[1] ?? ""
    assert.match(rule, /input:not\(\[type="checkbox"\]\)/)
    assert.match(rule, /textarea/)
    assert.match(rule, /select/)
    assert.match(rule, /\[contenteditable="true"\]/)
    assert.match(rule, /font-size: 16px !important/)
  }
})
