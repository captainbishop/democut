import type { ProjectEDL } from "../types/edl";

const round3 = (value: number): number => Math.round(value * 1000) / 1000;

/**
 * Move a chapter marker to a new time inside the video. Pass `sort = false`
 * while a drag is in progress so the list keeps its order until the drag ends.
 */
export function retimeChapter(
  edl: ProjectEDL,
  chapterId: string,
  time: number,
  sort = true,
): ProjectEDL {
  const target = edl.chapters.find((chapter) => chapter.id === chapterId);
  if (!target) return edl;
  const next = round3(Math.max(0, Math.min(edl.source.duration, time)));
  if (next === target.time) return edl;
  const chapters = edl.chapters.map((chapter) =>
    chapter.id === chapterId ? { ...chapter, time: next } : chapter,
  );
  if (sort) chapters.sort((a, b) => a.time - b.time);
  return { ...edl, chapters };
}

/** Rename a chapter. A blank title keeps the old one. */
export function renameChapter(
  edl: ProjectEDL,
  chapterId: string,
  title: string,
): ProjectEDL {
  const target = edl.chapters.find((chapter) => chapter.id === chapterId);
  const next = title.trim();
  if (!target || next === "" || next === target.title) return edl;
  return {
    ...edl,
    chapters: edl.chapters.map((chapter) =>
      chapter.id === chapterId ? { ...chapter, title: next } : chapter,
    ),
  };
}

export function removeChapter(edl: ProjectEDL, chapterId: string): ProjectEDL {
  if (!edl.chapters.some((chapter) => chapter.id === chapterId)) return edl;
  return {
    ...edl,
    chapters: edl.chapters.filter((chapter) => chapter.id !== chapterId),
  };
}
