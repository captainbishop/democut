import type { ProjectSummary } from "../types/edl";

/** The projects panel shows its filter field once the list is longer than this. */
export const PROJECT_FILTER_THRESHOLD = 6;

const MINUTE_MS = 60_000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;

function updatedAtOf(project: ProjectSummary): number {
  return Number.isFinite(project.updatedAt) ? project.updatedAt : 0;
}

/** Most recently edited first. Projects with the same timestamp keep their order. */
export function sortProjectsNewestFirst(
  projects: readonly ProjectSummary[],
): ProjectSummary[] {
  return [...projects].sort((a, b) => updatedAtOf(b) - updatedAtOf(a));
}

/** Keeps projects whose filename contains every word of the query, ignoring case. */
export function filterProjects(
  projects: readonly ProjectSummary[],
  query: string,
): ProjectSummary[] {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (terms.length === 0) return [...projects];
  return projects.filter((project) => {
    const name = project.filename.toLowerCase();
    return terms.every((term) => name.includes(term));
  });
}

/** "1 cut", "2 cuts". */
export function countLabel(count: number, noun: string): string {
  return `${count} ${count === 1 ? noun : `${noun}s`}`;
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/**
 * When a project was last edited, from a Unix time in seconds: "Just now",
 * "5 min ago", "3 hr ago", "Yesterday", "4 days ago", then a short date.
 * Returns an empty string when the time is missing.
 */
export function formatProjectDate(
  updatedAtSec: number,
  now: Date = new Date(),
  locale?: string,
): string {
  if (!Number.isFinite(updatedAtSec) || updatedAtSec <= 0) return "";
  const then = new Date(updatedAtSec * 1000);
  const elapsed = now.getTime() - then.getTime();

  // A server clock slightly ahead of the browser still reads as fresh.
  if (elapsed < MINUTE_MS) return "Just now";
  if (elapsed < HOUR_MS) return `${Math.floor(elapsed / MINUTE_MS)} min ago`;
  if (elapsed < DAY_MS) return `${Math.floor(elapsed / HOUR_MS)} hr ago`;

  const days = Math.round((startOfDay(now) - startOfDay(then)) / DAY_MS);
  if (days <= 1) return "Yesterday";
  if (days < 7) return `${days} days ago`;

  return new Intl.DateTimeFormat(locale, {
    month: "short",
    day: "numeric",
    ...(then.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  }).format(then);
}
