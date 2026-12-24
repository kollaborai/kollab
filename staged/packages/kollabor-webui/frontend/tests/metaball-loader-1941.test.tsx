// @vitest-environment jsdom
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";

const sourceRoot = join(import.meta.dirname, "../src");

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? sourceFiles(path) : /\.[jt]sx?$/.test(entry.name) ? [path] : [];
  });
}

describe("MetaballLoader", () => {
  it("replaces every spinning source indicator and renders small loaders to canvas", async () => {
    const spinningSites = sourceFiles(sourceRoot).filter((path) =>
      readFileSync(path, "utf8").includes("animate-spin"),
    );
    expect(spinningSites).toEqual([]);

    const { MetaballLoader } = await import("../src/components/ui/" + "metaball-loader");
    const markup = renderToStaticMarkup(<MetaballLoader size={16} />);
    expect(markup).toContain("<canvas");
    expect(markup).not.toContain("<svg");
  });

  it("shares one WebGL context across loaders of every size", async () => {
    const { MetaballLoader } = await import("../src/components/ui/" + "metaball-loader");
    const originalGetContext = HTMLCanvasElement.prototype.getContext;
    const webgl = fakeWebGLContext();
    const getContext = vi.fn(function (this: HTMLCanvasElement, type: string, ...args: unknown[]) {
      if (type === "webgl") return webgl as never;
      if (type === "2d") return fake2DContext() as never;
      return originalGetContext.call(this, type as never, ...args as never) as never;
    });
    HTMLCanvasElement.prototype.getContext = getContext as typeof HTMLCanvasElement.prototype.getContext;
    vi.stubGlobal("IntersectionObserver", class {
      observe() {}
      disconnect() {}
    });

    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => {
        root.render(createElement("div", null, ...Array.from({ length: 20 }, (_, index) =>
          createElement(MetaballLoader, { key: index, size: [12, 16, 56][index % 3] }),
        )));
      });
      expect(getContext.mock.calls.filter(([type]) => type === "webgl")).toHaveLength(1);
    } finally {
      await act(async () => root.unmount());
      host.remove();
      HTMLCanvasElement.prototype.getContext = originalGetContext;
      vi.unstubAllGlobals();
    }
  });

  it("uses the SVG ring when WebGL is unavailable", async () => {
    vi.resetModules();
    const { MetaballLoader } = await import("../src/components/ui/" + "metaball-loader");
    const originalGetContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, ...args) {
      if (type === "webgl") return null;
      if (type === "2d") return fake2DContext() as never;
      return originalGetContext.call(this, type, ...args);
    };
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => root.render(createElement(MetaballLoader, { size: 16 })));
      expect(host.querySelector("svg")).not.toBeNull();
      expect(host.querySelector("canvas")).toBeNull();
    } finally {
      await act(async () => root.unmount());
      host.remove();
      HTMLCanvasElement.prototype.getContext = originalGetContext;
    }
  });
});

function fake2DContext() {
  return { clearRect() {}, drawImage() {}, fillRect() {}, getImageData: () => ({ data: new Uint8ClampedArray(4) }) };
}

function fakeWebGLContext() {
  let next = 1;
  return {
    VERTEX_SHADER: 1, FRAGMENT_SHADER: 2, COMPILE_STATUS: 3, LINK_STATUS: 4,
    ARRAY_BUFFER: 5, STATIC_DRAW: 6, FLOAT: 7, COLOR_BUFFER_BIT: 8, TRIANGLES: 9,
    createShader: () => next++, shaderSource() {}, compileShader() {}, getShaderParameter: () => true,
    getShaderInfoLog: () => "", createProgram: () => next++, attachShader() {}, linkProgram() {},
    getProgramParameter: () => true, deleteProgram() {}, deleteShader() {}, useProgram() {},
    createBuffer: () => next++, bindBuffer() {}, bufferData() {}, getAttribLocation: () => 0,
    enableVertexAttribArray() {}, vertexAttribPointer() {}, getUniformLocation: () => ({}),
    getExtension: () => null, viewport() {}, clearColor() {}, clear() {}, uniform2f() {},
    uniform4fv() {}, uniform2fv() {}, uniform1fv() {}, uniform4f() {}, drawArrays() {},
    deleteBuffer() {},
  };
}
