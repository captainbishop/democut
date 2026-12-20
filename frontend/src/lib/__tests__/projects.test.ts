import { describe, expect, it } from "vitest";
import type { ProjectSummary } from "../../types/edl";
import {
  countLabel,
  filterProjects,
  formatProjectDate,
  sortProjectsNewestFirst,
} from "../projects";

function makeProject(overrides: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    projectId: "p1",
    filename: "demo.mp4",
    duration: 46,
    editedDuration: 45,
    cutCount: 1,
    zoomCount: 6,
    status: "ready",
    updatedAt: 1_700_000_000,
    ...overrides,
  };
}

function ids(projects: ProjectSummary[]): string[] {
  return projects.map((project) => project.projectId);
}

function seconds(date: Date): number {
  return date.getTime() / 1000;
}

describe("sortProjectsNewestFirst", () => {
  it("puts the most recently edited project first", () => {
    const projects = [
      makeProject({ projectId: "old", updatedAt: 100 }),
      makeProject({ projectId: "new", updatedAt: 300 }),
      makeProject({ projectId: "mid", updatedAt: 200 }),
    ];
    expect(ids(sortProjectsNewestFirst(projects))).toEqual(["new", "mid", "old"]);
  });

  it("keeps the given order for equal timestamps", () => {
    const projects = [
      makeProject({ projectId: "a", updatedAt: 100 }),
      makeProject({ projectId: "b", updatedAt: 100 }),
    ];
    expect(ids(sortProjectsNewestFirst(projects))).toEqual(["a", "b"]);
  });

  it("sorts a project without a usable timestamp last", () => {
    const projects = [
      makeProject({ projectId: "broken", updatedAt: Number.NaN }),
      makeProject({ projectId: "dated", updatedAt: 100 }),
    ];
    expect(ids(sortProjectsNewestFirst(projects))).toEqual(["dated", "broken"]);
  });

  it("leaves the input array untouched", () => {
    const projects = [
      makeProject({ projectId: "old", updatedAt: 100 }),
      makeProject({ projectId: "new", updatedAt: 300 }),
    ];
    sortProjectsNewestFirst(projects);
    expect(ids(projects)).toEqual(["old", "new"]);
  });
});

describe("filterProjects", () => {
  const projects = [
    makeProject({ projectId: "a", filename: "Onboarding Walkthrough.mp4" }),
    makeProject({ projectId: "b", filename: "checkout-flow.webm" }),
    makeProject({ projectId: "c", filename: "onboarding-v2.mov" }),
  ];

  it("returns every project for an empty or blank query", () => {
    expect(ids(filterProjects(projects, ""))).toEqual(["a", "b", "c"]);
    expect(ids(filterProjects(projects, "   "))).toEqual(["a", "b", "c"]);
  });

  it("matches part of a filename whatever the case", () => {
    expect(ids(filterProjects(projects, "ONBOARD"))).toEqual(["a", "c"]);
  });

  it("needs every word of the query to match", () => {
    expect(ids(filterProjects(projects, "onboarding mov"))).toEqual(["c"]);
  });

  it("returns nothing when no filename matches", () => {
    expect(filterProjects(projects, "pricing")).toEqual([]);
  });
});

describe("countLabel", () => {
  it("uses the singular for one and the plural otherwise", () => {
    expect(countLabel(1, "cut")).toBe("1 cut");
    expect(countLabel(0, "cut")).toBe("0 cuts");
    expect(countLabel(6, "zoom")).toBe("6 zooms");
  });
});

describe("formatProjectDate", () => {
  const now = new Date(2026, 5, 18, 15, 0, 0);

  it("reads as fresh inside the first minute", () => {
    expect(formatProjectDate(seconds(new Date(2026, 5, 18, 14, 59, 30)), now)).toBe(
      "Just now",
    );
  });

  it("reads as fresh when the server clock runs ahead", () => {
    expect(formatProjectDate(seconds(new Date(2026, 5, 18, 15, 0, 20)), now)).toBe(
      "Just now",
    );
  });

  it("counts minutes, then hours, within a day", () => {
    expect(formatProjectDate(seconds(new Date(2026, 5, 18, 14, 55)), now)).toBe(
      "5 min ago",
    );
    expect(formatProjectDate(seconds(new Date(2026, 5, 18, 12, 0)), now)).toBe(
      "3 hr ago",
    );
    expect(formatProjectDate(seconds(new Date(2026, 5, 17, 16, 0)), now)).toBe(
      "23 hr ago",
    );
  });

  it("says Yesterday for the previous calendar day", () => {
    expect(formatProjectDate(seconds(new Date(2026, 5, 17, 9, 0)), now)).toBe(
      "Yesterday",
    );
  });

  it("counts days for the rest of the week", () => {
    expect(formatProjectDate(seconds(new Date(2026, 5, 16, 23, 0)), now)).toBe(
      "2 days ago",
    );
    expect(formatProjectDate(seconds(new Date(2026, 5, 12, 8, 0)), now)).toBe(
      "6 days ago",
    );
  });

  it("switches to a short date after a week", () => {
    expect(
      formatProjectDate(seconds(new Date(2026, 5, 11, 8, 0)), now, "en-US"),
    ).toBe("Jun 11");
  });

  it("adds the year for a project from another year", () => {
    expect(
      formatProjectDate(seconds(new Date(2025, 11, 14, 8, 0)), now, "en-US"),
    ).toBe("Dec 14, 2025");
  });

  it("returns an empty string for a missing time", () => {
    expect(formatProjectDate(0, now)).toBe("");
    expect(formatProjectDate(Number.NaN, now)).toBe("");
  });
});
