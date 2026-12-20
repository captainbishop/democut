import type { VideoLook } from "../types/edl";
import { lookTintCss, lookVignetteCss } from "../engine/look";

/**
 * The parts of the look a CSS filter cannot do, as layers over the video:
 * a color that multiplies it for warmth, and the vignette. The parent needs
 * `isolation: isolate` so the tint blends with the video alone.
 */
export default function LookOverlay({ look }: { look: VideoLook | undefined }) {
  const tint = lookTintCss(look);
  const vignette = lookVignetteCss(look);
  return (
    <>
      {tint && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 mix-blend-multiply"
          style={{ background: tint }}
        />
      )}
      {vignette && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{ background: vignette }}
        />
      )}
    </>
  );
}
