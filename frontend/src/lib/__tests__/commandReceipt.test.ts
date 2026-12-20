import { describe, expect, it } from "vitest";
import type { CommandAction, CommandUnapplied } from "../../types/edl";
import {
  hasAppliedEdit,
  nothingUnderstood,
  receiptChips,
} from "../commandReceipt";

const cut: CommandAction = {
  tool: "cut_time_range",
  summary: "Cut 0:02 to 0:04.",
  changed: true,
};
const noZoom: CommandAction = {
  tool: "remove_zoom",
  summary: "There is no third zoom.",
  changed: false,
};
const sparkle: CommandUnapplied = {
  text: "make it sparkle",
  reason: "not_understood",
};
const shadow: CommandUnapplied = {
  text: "don't remove the shadow",
  reason: "negated",
};

describe("receiptChips", () => {
  it("shows an applied edit as its summary", () => {
    expect(receiptChips([cut])).toEqual([
      { kind: "applied", text: "Cut 0:02 to 0:04." },
    ]);
  });

  it("treats an action from an older server as applied", () => {
    const legacy: CommandAction = { tool: "set_backdrop", summary: "Backdrop set." };
    expect(receiptChips([legacy])[0].kind).toBe("applied");
    expect(hasAppliedEdit([legacy])).toBe(true);
  });

  it("marks a tool that changed nothing", () => {
    expect(receiptChips([noZoom])).toEqual([
      { kind: "unchanged", text: "No change: There is no third zoom." },
    ]);
  });

  it("lists the parts that were not applied after the edits", () => {
    expect(receiptChips([cut], [sparkle, shadow])).toEqual([
      { kind: "applied", text: "Cut 0:02 to 0:04." },
      { kind: "not-understood", text: "Not understood: make it sparkle" },
      { kind: "kept", text: "Left unchanged: don't remove the shadow" },
    ]);
  });

  it("adds the suggested wording when there is one", () => {
    const chips = receiptChips(
      [],
      [{ ...sparkle, suggestion: "switch to sunset" }],
    );
    expect(chips[0].text).toBe(
      'Not understood: make it sparkle. Try "switch to sunset".',
    );
  });
});

describe("a part that was read but could not be carried out", () => {
  const needsModel: CommandUnapplied = {
    text: "rewrite the script",
    reason: "needs_model",
    detail: "Rewriting the narration needs the AI model, and it is switched off.",
  };
  const failed: CommandUnapplied = {
    text: "rewrite the narration",
    reason: "failed",
    detail: "ElevenLabs couldn't voice the new narration, so nothing was changed.",
  };

  it("shows the reason from the server and never calls it not understood", () => {
    expect(receiptChips([], [needsModel])).toEqual([
      { kind: "blocked", text: needsModel.detail },
    ]);
    expect(receiptChips([cut], [failed])).toEqual([
      { kind: "applied", text: "Cut 0:02 to 0:04." },
      { kind: "blocked", text: failed.detail },
    ]);
    expect(nothingUnderstood([], [needsModel])).toBe(false);
    expect(nothingUnderstood([], [failed])).toBe(false);
  });

  it("still says something when the server sent no reason", () => {
    expect(receiptChips([], [{ ...failed, detail: "" }])[0].text).toBe(
      "Couldn't do this part: rewrite the narration",
    );
  });
});

describe("hasAppliedEdit", () => {
  it("is false when every tool left the project as it was", () => {
    expect(hasAppliedEdit([noZoom])).toBe(false);
    expect(hasAppliedEdit([])).toBe(false);
  });

  it("is true when at least one tool changed the project", () => {
    expect(hasAppliedEdit([noZoom, cut])).toBe(true);
  });
});

describe("nothingUnderstood", () => {
  it("is true when no part of the instruction was read", () => {
    expect(nothingUnderstood([], [sparkle])).toBe(true);
    expect(nothingUnderstood([], [])).toBe(true);
  });

  it("is false when something was applied, skipped on purpose or a no-op", () => {
    expect(nothingUnderstood([cut], [sparkle])).toBe(false);
    expect(nothingUnderstood([], [shadow])).toBe(false);
    expect(nothingUnderstood([noZoom], [])).toBe(false);
  });
});
