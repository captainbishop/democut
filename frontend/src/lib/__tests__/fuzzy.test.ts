import { describe, expect, it } from "vitest";
import { fuzzyScore, pushRecent, rankFuzzy } from "../fuzzy";
import {
  firstMatchFrom,
  matchCountLabel,
  matchingWordIds,
  stepMatch,
} from "../transcriptSearch";
import { liveUrlProblem, repoInputProblem } from "../repoInput";
import { forgetScroll, recallScroll, rememberScroll } from "../scrollMemory";

describe("fuzzyScore", () => {
  it("matches letters in order and nothing else", () => {
    expect(fuzzyScore("exp", "Export")).not.toBeNull();
    expect(fuzzyScore("tgc", "Toggle captions")).not.toBeNull();
    expect(fuzzyScore("xyz", "Export")).toBeNull();
    expect(fuzzyScore("tropxe", "Export")).toBeNull();
  });

  it("scores an empty query as a match for everything", () => {
    expect(fuzzyScore("", "Anything")).toBe(0);
    expect(fuzzyScore("   ", "Anything")).toBe(0);
  });

  it("prefers a whole word to scattered letters, and the start of the text to the middle", () => {
    const whole = fuzzyScore("theme", "Apply theme: Midnight") ?? 0;
    const scattered = fuzzyScore("theme", "Toggle the header menu") ?? 0;
    expect(whole).toBeGreaterThan(scattered);
    expect(fuzzyScore("und", "Undo") ?? 0).toBeGreaterThan(fuzzyScore("und", "Play round") ?? 0);
  });
});

describe("rankFuzzy", () => {
  const items = ["Redo", "Undo", "Export", "Show shortcuts", "Toggle captions"];

  it("keeps the given order for an empty query", () => {
    expect(rankFuzzy(items, "", (item) => item).map((r) => r.item)).toEqual(items);
  });

  it("puts the best match first and leaves out the rest", () => {
    expect(rankFuzzy(items, "do", (item) => item).map((r) => r.item)).toEqual([
      "Redo",
      "Undo",
    ]);
    expect(rankFuzzy(items, "cap", (item) => item)[0].item).toBe("Toggle captions");
    expect(rankFuzzy(items, "zzz", (item) => item)).toEqual([]);
  });

  it("matches keywords too, behind titles", () => {
    const commands = [
      { title: "Toggle captions", keywords: "subtitles cc" },
      { title: "Subtitles file", keywords: "" },
    ];
    const ranked = rankFuzzy(commands, "subtitles", (c) => [c.title, c.keywords]);
    expect(ranked.map((r) => r.item.title)).toEqual(["Subtitles file", "Toggle captions"]);
  });
});

describe("pushRecent", () => {
  it("moves a repeat to the front and keeps the list short", () => {
    expect(pushRecent(["a", "b", "c"], "c")).toEqual(["c", "a", "b"]);
    expect(pushRecent(["a", "b", "c"], "d", 3)).toEqual(["d", "a", "b"]);
  });
});

describe("transcript search", () => {
  const words = [
    { id: "w1", text: "Open", start: 0 },
    { id: "w2", text: "the", start: 1 },
    { id: "w3", text: "Editor,", start: 2 },
    { id: "w4", text: "then", start: 3 },
    { id: "w5", text: "edit", start: 4 },
  ];

  it("finds every word that contains the query, whatever the case", () => {
    expect(matchingWordIds(words, "edit")).toEqual(["w3", "w5"]);
    expect(matchingWordIds(words, " THE ")).toEqual(["w2", "w4"]);
    expect(matchingWordIds(words, "")).toEqual([]);
    expect(matchingWordIds(words, "zebra")).toEqual([]);
  });

  it("steps forward and back, going round at the ends", () => {
    expect(stepMatch(-1, 3, 1)).toBe(0);
    expect(stepMatch(-1, 3, -1)).toBe(2);
    expect(stepMatch(2, 3, 1)).toBe(0);
    expect(stepMatch(0, 3, -1)).toBe(2);
    expect(stepMatch(0, 0, 1)).toBe(-1);
  });

  it("starts from the playhead", () => {
    const matches = matchingWordIds(words, "edit");
    expect(firstMatchFrom(words, matches, 0)).toBe(0);
    expect(firstMatchFrom(words, matches, 2.5)).toBe(1);
    expect(firstMatchFrom(words, matches, 9)).toBe(0);
    expect(firstMatchFrom(words, [], 0)).toBe(-1);
  });

  it("labels the count", () => {
    expect(matchCountLabel("", -1, 0)).toBe("");
    expect(matchCountLabel("x", -1, 0)).toBe("No matches");
    expect(matchCountLabel("x", 2, 12)).toBe("3 of 12");
    expect(matchCountLabel("x", -1, 12)).toBe("12");
  });
});

describe("repo and link checks", () => {
  it("lets through what the server may accept", () => {
    for (const value of [
      "owner/repo",
      "https://github.com/owner/repo",
      "https://example.com",
      "github.com/owner/repo",
      "/Users/me/My Project",
      "~/code/app",
      "democut",
    ]) {
      expect(repoInputProblem(value)).toBeNull();
    }
  });

  it("stops what no source accepts", () => {
    expect(repoInputProblem("   ")).not.toBeNull();
    expect(repoInputProblem("my cool app")).not.toBeNull();
    expect(repoInputProblem("https://")).not.toBeNull();
  });

  it("wants a full address for the live link, or nothing", () => {
    expect(liveUrlProblem("")).toBeNull();
    expect(liveUrlProblem("https://app.example.com/demo")).toBeNull();
    expect(liveUrlProblem("http://localhost:3000")).toBeNull();
    expect(liveUrlProblem("app.example.com")).not.toBeNull();
    expect(liveUrlProblem("https://nodot")).not.toBeNull();
    expect(liveUrlProblem("ftp://example.com")).not.toBeNull();
  });
});

describe("scroll memory", () => {
  it("returns what was stored for a key and zero for the rest", () => {
    rememberScroll("inspector:p1:theme", 240);
    rememberScroll("inspector:p1:frame", -5);
    expect(recallScroll("inspector:p1:theme")).toBe(240);
    expect(recallScroll("inspector:p1:frame")).toBe(0);
    expect(recallScroll("inspector:p1:look")).toBe(0);
    forgetScroll("inspector:p1:");
    expect(recallScroll("inspector:p1:theme")).toBe(0);
  });
});
