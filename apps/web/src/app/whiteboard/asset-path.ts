/**
 * Where Excalidraw loads its fonts from: Trameo itself (ADR 0029), never a CDN. Imported
 * before Excalidraw, which registers its fonts when its module is evaluated.
 *
 * Excalidraw always adds a CDN address after ours, as a fallback: it is removed from the
 * fonts it registers, so that no font is ever asked from a third party (the content
 * security policy would block it anyway, with an error per font).
 */
declare global {
  interface Window {
    EXCALIDRAW_ASSET_PATH?: string | string[];
  }
}

window.EXCALIDRAW_ASSET_PATH = "/excalidraw/";

const CDN_SOURCE = /,\s*url\(https:\/\/esm\.sh\/@excalidraw\/[^)]*\)(?:\s*format\([^)]*\))?/g;
const NativeFontFace = window.FontFace;

if (NativeFontFace) {
  window.FontFace = class extends NativeFontFace {
    constructor(family: string, source: string | BufferSource, descriptors?: FontFaceDescriptors) {
      super(
        family,
        typeof source === "string" ? source.replace(CDN_SOURCE, "") : source,
        descriptors,
      );
    }
  };
}

export {};
