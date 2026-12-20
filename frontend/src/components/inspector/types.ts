import type { CaptionStyle, ProjectEDL, VideoStyle } from "../../types/edl";

export type ProjectUpdater = (updater: (edl: ProjectEDL) => ProjectEDL) => void;

/** What every inspector tab is given. A tab uses the parts it needs. */
export interface InspectorTabProps {
  project: ProjectEDL;
  onUpdate: ProjectUpdater;
  selectedZoomId: string | null;
  onSelectZoom: (id: string) => void;
  onSeek: (t: number) => void;
  onSilenceThresholdChange: (silenceThreshold: number) => void;
  onAddZoomAtPlayhead: () => void;
  onAddChapterAtPlayhead: () => void;
}

export function patchStyle(onUpdate: ProjectUpdater, patch: Partial<VideoStyle>): void {
  onUpdate((edl) => ({ ...edl, style: { ...edl.style, ...patch } }));
}

export function patchCaptions(
  onUpdate: ProjectUpdater,
  patch: Partial<CaptionStyle>,
): void {
  onUpdate((edl) => ({
    ...edl,
    style: { ...edl.style, captions: { ...edl.style.captions, ...patch } },
  }));
}
