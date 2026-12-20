import { useEffect, useRef } from "react";
import type { ProjectEDL } from "../types/edl";
import { clamp } from "../lib/format";
import { setStageFocus, useEdlDiff, useStageFocus } from "../lib/studioBus";

interface TimelineMarksProps {
  project: ProjectEDL;
  duration: number;
  selectedZoomId: string | null;
  selectedCutId: string | null;
  selectedChapterId: string | null;
}

const percent = (time: number, duration: number) => clamp(time / duration, 0, 1) * 100;

/**
 * Two overlays for the timeline track. The stretches the last text edit
 * changed pulse for a moment. And while a cut, chapter or zoom is picked,
 * the rest of the track dims so the picked stretch stands out.
 */
export default function TimelineMarks({
  project,
  duration,
  selectedZoomId,
  selectedCutId,
  selectedChapterId,
}: TimelineMarksProps) {
  const diff = useEdlDiff();
  const focus = useStageFocus();
  const firstRun = useRef(true);

  const cut = project.cuts.find((item) => item.id === selectedCutId) ?? null;
  const chapter = project.chapters.find((item) => item.id === selectedChapterId) ?? null;
  const zoom = project.zoomKeyframes.find((item) => item.id === selectedZoomId) ?? null;

  // A cut or chapter keeps the floor while it is picked.
  useEffect(() => {
    if (cut) setStageFocus({ start: cut.start, end: cut.end });
    else if (chapter) {
      setStageFocus({ start: chapter.time, end: chapter.time + chapter.durationSec });
    } else setStageFocus(null);
    // Only the picked stretch matters, not the object it came from.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cut?.id, cut?.start, cut?.end, chapter?.id, chapter?.time, chapter?.durationSec]);

  // A zoom stays picked for a long time, so its spotlight is brief.
  useEffect(() => {
    if (firstRun.current) {
      firstRun.current = false;
      return;
    }
    if (!zoom) return;
    setStageFocus({
      start: zoom.start,
      end: zoom.end,
      point: { x: zoom.targetX, y: zoom.targetY },
      brief: true,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zoom?.id]);

  useEffect(() => () => setStageFocus(null), []);

  return (
    <>
      {focus && (
        <>
          <div
            aria-hidden="true"
            className="stage-quiet stage-scrim pointer-events-none absolute inset-y-0 left-0 z-[6]"
            style={{ width: `${percent(focus.start, duration)}%` }}
          />
          <div
            aria-hidden="true"
            className="stage-quiet stage-scrim pointer-events-none absolute inset-y-0 right-0 z-[6]"
            style={{ width: `${100 - percent(focus.end, duration)}%` }}
          />
        </>
      )}
      {diff.regions.map((region, index) => (
        <div
          key={`${region.kind}-${region.start}-${region.end}-${index}`}
          aria-hidden="true"
          data-diff-region={region.kind}
          className="diff-region pointer-events-none absolute inset-y-0 z-[13] rounded-[3px]"
          style={{
            left: `${percent(region.start, duration)}%`,
            width: `max(3px, ${percent(region.end, duration) - percent(region.start, duration)}%)`,
          }}
        />
      ))}
    </>
  );
}
