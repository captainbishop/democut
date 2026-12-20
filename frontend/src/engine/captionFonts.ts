import { useEffect, useState } from "react";
import type { CaptionFont } from "../types/edl";
import { CAPTION_FONTS, captionFont, type CaptionFontSpec } from "./captionStyles";

const STYLE_ID = "caption-font-faces";

/** The CSS family a bundled caption font is registered under. */
export function captionFontFamily(font: CaptionFontSpec): string {
  return `DemoCut ${font.label}`;
}

/** Where the backend serves a font file, the same one the export draws with. */
export function captionFontUrl(font: CaptionFontSpec): string {
  return `/api/fonts/${font.file}`;
}

/** The `@font-face` rules for every caption font. */
export function captionFontFaceCss(): string {
  return CAPTION_FONTS.map((font) => {
    const format = font.file.endsWith(".ttf") ? "truetype" : "opentype";
    return (
      `@font-face { font-family: "${captionFontFamily(font)}"; ` +
      `src: url("${captionFontUrl(font)}") format("${format}"); ` +
      "font-weight: 700; font-style: normal; font-display: swap; }"
    );
  }).join("\n");
}

/**
 * CSS `font-family` for a caption font, or undefined for the preset's own
 * face, which is the app font.
 */
export function captionFontStack(id: CaptionFont | undefined): string | undefined {
  const font = captionFont(id);
  return font ? `"${captionFontFamily(font)}", var(--font-sans)` : undefined;
}

/**
 * Declares the caption fonts once. A browser only downloads a declared face
 * when some text on the page uses it, so each file loads on first use.
 */
export function useCaptionFontFaces(): void {
  useEffect(() => {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = captionFontFaceCss();
    document.head.appendChild(style);
  }, []);
}

/** Counts finished font loads, so text measured before a load is measured again. */
export function useFontLoads(): number {
  const [loads, setLoads] = useState(0);
  useEffect(() => {
    const fonts = document.fonts;
    if (!fonts) return;
    const bump = () => setLoads((count) => count + 1);
    fonts.addEventListener("loadingdone", bump);
    return () => fonts.removeEventListener("loadingdone", bump);
  }, []);
  return loads;
}
