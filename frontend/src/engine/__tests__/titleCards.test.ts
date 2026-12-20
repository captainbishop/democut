import { describe, expect, it } from "vitest";
import VECTORS from "./title_card_vectors.json";
import { computePlaybackSpans } from "../playback";
import {
  TITLE_CARDS,
  addTitleCard,
  autoGround,
  cardAccent,
  cardAt,
  cardAtSourceTime,
  cardEnvelope,
  cardGround,
  cardText,
  caretOn,
  chipState,
  cleanCardLines,
  freeSlot,
  headingFont,
  layoutCard,
  layoutWordmark,
  linesExit,
  mixRgb,
  moveTitleCard,
  normalizeTitleCards,
  placeCard,
  removeTitleCard,
  resizeTitleCard,
  resolveCards,
  starterCard,
  tokenState,
  typedChars,
  updateTitleCard,
  wordmarkState,
  type TitleCard,
  type TitleCardAnimation,
} from "../titleCards";
import { sourceToEditedTime } from "../playback";
import { normalizeProjectEdl, type CutSegment, type ProjectEDL, type VideoStyle } from "../../types/edl";

const EPS = 1e-5;

function measure(text: string, size: number): number {
  const widths = VECTORS.measure;
  let total = 0;
  for (const char of Array.from(text)) {
    if (char === " ") total += widths.space;
    else total += char !== char.toLowerCase() ? widths.upper : widths.other;
  }
  return total * size;
}

/** Compare nested numbers one by one, within a tolerance. */
function expectClose(actual: unknown, expected: unknown, where = ""): void {
  if (Array.isArray(expected)) {
    expect(Array.isArray(actual), where).toBe(true);
    expect((actual as unknown[]).length, where).toBe(expected.length);
    expected.forEach((value, index) =>
      expectClose((actual as unknown[])[index], value, `${where}[${index}]`),
    );
  } else if (expected !== null && typeof expected === "object") {
    const record = actual as Record<string, unknown>;
    expect(Object.keys(record).sort(), where).toEqual(Object.keys(expected).sort());
    for (const [key, value] of Object.entries(expected)) {
      expectClose(record[key], value, `${where}.${key}`);
    }
  } else if (typeof expected === "number") {
    expect(Math.abs((actual as number) - expected), where).toBeLessThanOrEqual(EPS);
  } else {
    expect(actual, where).toEqual(expected);
  }
}

function card(fields: Partial<TitleCard> & { id: string }): TitleCard {
  return {
    start: 0,
    duration: 2.8,
    lines: ["Cloud agents."],
    kind: "title",
    chip: null,
    wordmark: null,
    animation: "words",
    ground: "auto",
    accent: null,
    align: "center",
    enabled: true,
    ...fields,
  };
}

function project(cards: TitleCard[], duration = 20): ProjectEDL {
  return normalizeProjectEdl({
    projectId: "cards",
    source: {
      filename: "demo.mp4",
      width: 1280,
      height: 720,
      fps: 30,
      duration,
      hasAudio: true,
      mediaUrl: "",
    },
    words: [],
    cuts: [],
    zoomKeyframes: [],
    chapters: [],
    cards,
    waveform: { samplesPerSecond: 20, peaks: [] },
    style: { backdrop: "midnight-indigo" } as VideoStyle,
    status: "ready",
    errorMessage: null,
  });
}

describe("title card timing parity", () => {
  it.each(VECTORS.timing.map((vector, index) => [`${vector.fn} ${index}`, vector] as const))(
    "%s matches the export",
    (_name, vector) => {
      const args = vector.args as unknown[];
      const actual = vector.times.map((moment) => {
        if (vector.fn === "token") {
          const [animation, order, count, line, lines, phase] = args as [
            TitleCardAnimation, number, number, number, number, number,
          ];
          const state = tokenState(animation, order, count, line, lines, moment, phase);
          return [state.alpha, state.drop, state.mix];
        }
        if (vector.fn === "chip") {
          const [animation, order, count, line, lines, chars, phase] = args as [
            TitleCardAnimation, number, number, number, number, number, number,
          ];
          return chipState(animation, order, count, line, lines, chars, moment, phase);
        }
        if (vector.fn === "typed") {
          const [chars, phase] = args as [number, number];
          return [typedChars(moment, chars, phase), caretOn(moment, chars, phase) ? 1 : 0];
        }
        if (vector.fn === "envelope") {
          const [length, opens, closes] = args as [number, boolean, boolean];
          return cardEnvelope(moment, length, opens, closes);
        }
        const [animation, length, hasLines] = args as [TitleCardAnimation, number, boolean];
        const state = wordmarkState(animation, moment, length, hasLines);
        return [state.alpha, state.drop, state.mix, linesExit(moment, length, hasLines, true)];
      });
      expectClose(actual, vector.expected, vector.fn);
    },
  );
});

describe("title card layout parity", () => {
  it.each(VECTORS.layout.map((vector) => [vector.name, vector] as const))(
    "%s matches the export",
    (_name, vector) => {
      const layout = layoutCard(
        vector.lines,
        vector.chip,
        vector.kind as TitleCard["kind"],
        vector.align as TitleCard["align"],
        vector.width,
        vector.height,
        vector.capHeight,
        measure,
      );
      expectClose(layout, vector.expected, vector.name);
    },
  );

  it.each(
    VECTORS.wordmark.map(
      (vector) => [`${vector.text} ${vector.width}x${vector.height}`, vector] as const,
    ),
  )("wordmark %s matches the export", (_name, vector) => {
    expectClose(
      layoutWordmark(vector.text, vector.width, vector.height, vector.capHeight, measure),
      vector.expected,
      vector.text,
    );
  });
});

describe("title cards through cuts", () => {
  it.each(VECTORS.resolve.map((vector) => [vector.name, vector] as const))(
    "%s matches the export",
    (_name, vector) => {
      const cuts = (vector.cuts as Array<Omit<CutSegment, "enabled">>).map((cut) => ({
        ...cut,
        enabled: true,
      }));
      const spans = computePlaybackSpans(
        vector.duration,
        cuts,
        vector.silenceMode as "cut" | "speedup",
        vector.silenceSpeed,
      );
      const resolved = resolveCards(vector.cards as TitleCard[], spans, vector.duration);
      expectClose(
        resolved.map((item) => ({
          id: item.card.id,
          start: item.start,
          end: item.end,
          opens: item.opens,
          closes: item.closes,
        })),
        vector.expected,
        vector.name,
      );
      for (const [sourceT, cardId, local] of vector.at as Array<
        [number, string | null, number | null]
      >) {
        const hit = cardAt(resolved, sourceToEditedTime(sourceT, spans));
        expect(hit ? hit.item.card.id : null, `t=${sourceT}`).toBe(cardId);
        if (hit && local !== null) expect(Math.abs(hit.local - local)).toBeLessThanOrEqual(EPS);
        expect(cardAtSourceTime(resolved, spans, sourceT)?.item.card.id ?? null).toBe(cardId);
      }
    },
  );
});

describe("loading title cards", () => {
  it("gives a project saved before title cards an empty list", () => {
    const edl = project([]);
    const { cards: _cards, ...older } = edl;
    expect(normalizeProjectEdl(older as ProjectEDL).cards).toEqual([]);
  });

  it("replaces values it does not know and drops entries with no id", () => {
    const cards = normalizeTitleCards([
      {
        id: "card_0",
        start: -3,
        duration: 40,
        lines: ["  Cloud   agents. ", "", "second", "third", "fourth"],
        kind: "poster",
        animation: "spin",
        ground: "plaid",
        align: "right",
        accent: "#FFAA00",
        chip: "   ",
        wordmark: 7,
      },
      { start: 2 },
      "not a card",
    ]);
    expect(cards).toEqual([
      card({
        id: "card_0",
        start: 0,
        duration: 10,
        lines: ["Cloud agents.", "second", "third"],
        accent: "#ffaa00",
      }),
    ]);
    expect(normalizeTitleCards("oops")).toEqual([]);
  });

  it("splits typed text into at most three clean lines", () => {
    expect(cleanCardLines("One\n\n  two  words \nthree\nfour")).toEqual([
      "One",
      "two words",
      "three",
    ]);
  });
});

describe("title card colors", () => {
  it("picks the ground from the backdrop", () => {
    const one = card({ id: "c" });
    expect(autoGround({ backdrop: "midnight-indigo" } as VideoStyle)).toBe("dark");
    expect(autoGround({ backdrop: "solid-white" } as VideoStyle)).toBe("light");
    expect(autoGround({ backdrop: "mist" } as VideoStyle)).toBe("light");
    expect(
      autoGround({ backdrop: "custom-color", backdropColor: "#fafafa" } as VideoStyle),
    ).toBe("light");
    expect(autoGround({ backdrop: "custom-image" } as VideoStyle)).toBe("dark");
    expect(cardGround({ ...one, ground: "blur" }, { backdrop: "mist" } as VideoStyle)).toBe(
      "blur",
    );
  });

  it("falls back to the default accent and font", () => {
    const plain = { backdrop: "mist" } as VideoStyle;
    const themed = { accentColor: "#0EA5E9", headingFont: "montserrat" } as unknown as VideoStyle;
    expect(cardAccent(card({ id: "c" }), plain)).toBe(TITLE_CARDS.defaultAccent);
    expect(cardAccent(card({ id: "c", accent: "#22c55e" }), themed)).toBe("#22c55e");
    expect(cardAccent(card({ id: "c" }), themed)).toBe("#0ea5e9");
    expect(headingFont(plain).id).toBe("inter");
    expect(headingFont(themed).id).toBe("montserrat");
  });

  it("mixes from the accent to the text color", () => {
    expect(mixRgb([249, 115, 22], [245, 245, 242], 0)).toEqual([249, 115, 22]);
    expect(mixRgb([249, 115, 22], [245, 245, 242], 1)).toEqual([245, 245, 242]);
    expect(mixRgb([0, 0, 0], [255, 255, 255], 0.5)).toEqual([128, 128, 128]);
  });
});

describe("title card edits", () => {
  const three = () =>
    project([
      card({ id: "card_0", start: 0, duration: 2.8 }),
      card({ id: "card_1", start: 8, duration: 2.6, kind: "section", lines: ["Build and test"] }),
      card({ id: "card_2", start: 16.4, duration: 3.6, kind: "end", lines: ["Ready to ship."] }),
    ]);

  it("starts an intro at the start, a section at the playhead and an end at the end", () => {
    let edl = project([]);
    const intro = starterCard(edl, "title", 7)!;
    edl = addTitleCard(edl, intro);
    const section = starterCard(edl, "section", 7)!;
    edl = addTitleCard(edl, section);
    const end = starterCard(edl, "end", 7)!;
    edl = addTitleCard(edl, end);
    expect(edl.cards!.map((item) => [item.kind, item.start, item.duration])).toEqual([
      ["title", 0, 2.8],
      ["section", 7, 2.6],
      ["end", 16.4, 3.6],
    ]);
    expect(new Set(edl.cards!.map((item) => item.id)).size).toBe(3);
    expect(intro.lines.length).toBeGreaterThan(0);
  });

  it("moves a starter clear of a card that is in the way", () => {
    const edl = three();
    const second = starterCard(edl, "title", 0)!;
    expect(second.start).toBe(2.8);
    const atPlayhead = starterCard(edl, "section", 9)!;
    expect(atPlayhead.start).toBe(10.6);
    const closing = starterCard(edl, "end", 0)!;
    expect(closing.start + closing.duration).toBeCloseTo(16.4, 6);
  });

  it("has no starter when no gap can hold a card", () => {
    const full = project([card({ id: "a", start: 0, duration: 2.8 })], 3.2);
    expect(starterCard(full, "section", 1)).toBeNull();
    expect(placeCard(full.cards!, 1, 2, 3.2)).toBeNull();
  });

  it("shortens a card only when the free stretch is short", () => {
    const cards = [card({ id: "a", start: 0, duration: 3 }), card({ id: "b", start: 4.5, duration: 3 })];
    expect(placeCard(cards, 3.2, 2.6, 8)).toEqual({ start: 3, duration: 1.5 });
    expect(freeSlot(cards, 3.2, 20)).toEqual({ from: 3, to: 4.5 });
    expect(freeSlot(cards, 1, 20)).toBeNull();
  });

  it("stops a moved card at its neighbors and the ends of the video", () => {
    const edl = three();
    expect(moveTitleCard(edl, "card_1", 1).cards![1].start).toBe(2.8);
    expect(moveTitleCard(edl, "card_1", 15).cards![1].start).toBe(13.8);
    expect(moveTitleCard(edl, "card_2", 30).cards![2].start).toBe(16.4);
    expect(moveTitleCard(edl, "card_0", -4)).toBe(edl);
    expect(moveTitleCard(edl, "missing", 4)).toBe(edl);
  });

  it("keeps a resized card between one and ten seconds and off its neighbors", () => {
    const edl = three();
    const grown = resizeTitleCard(edl, "card_1", "end", 30).cards![1];
    expect([grown.start, grown.duration]).toEqual([8, 8.4]);
    const shrunk = resizeTitleCard(edl, "card_1", "end", 8.2).cards![1];
    expect(shrunk.duration).toBe(1);
    const pulled = resizeTitleCard(edl, "card_1", "start", 0).cards![1];
    expect([pulled.start, pulled.duration]).toEqual([2.8, 7.8]);
    const pushed = resizeTitleCard(edl, "card_1", "start", 10.4).cards![1];
    expect([pushed.start, pushed.duration]).toEqual([9.6, 1]);
    const long = project([card({ id: "a", start: 2, duration: 3 })], 60);
    expect(resizeTitleCard(long, "a", "end", 50).cards![0].duration).toBe(10);
  });

  it("holds a new length to the room before the next card", () => {
    const edl = three();
    expect(updateTitleCard(edl, "card_0", { duration: 9 }).cards![0].duration).toBe(8);
    expect(updateTitleCard(edl, "card_2", { duration: 9 }).cards![2].duration).toBe(3.6);
    expect(updateTitleCard(edl, "card_0", { duration: 0.2 }).cards![0].duration).toBe(1);
    const restyled = updateTitleCard(edl, "card_0", { ground: "blur", lines: ["New"] });
    expect(restyled.cards![0]).toMatchObject({ ground: "blur", lines: ["New"], duration: 2.8 });
  });

  it("removes one card and leaves the rest", () => {
    const edl = three();
    expect(removeTitleCard(edl, "card_1").cards!.map((item) => item.id)).toEqual([
      "card_0",
      "card_2",
    ]);
    expect(removeTitleCard(edl, "missing")).toBe(edl);
  });

  it("names a card by its words", () => {
    expect(
      cardText(card({ id: "c", lines: ["Now in beta on"], chip: "macOS", wordmark: "Grok" })),
    ).toBe("Now in beta on / [macOS] / Grok");
  });
});
