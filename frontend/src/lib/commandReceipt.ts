import type { CommandAction, CommandUnapplied } from "../types/edl";

export type ReceiptChipKind =
  | "applied"
  | "unchanged"
  | "not-understood"
  | "kept"
  | "blocked";

export interface ReceiptChip {
  kind: ReceiptChipKind;
  text: string;
}

/** True when a command changed the project, so there is something to save and undo. */
export function hasAppliedEdit(actions: CommandAction[]): boolean {
  return actions.some((action) => action.changed !== false);
}

/**
 * True when no part of the instruction was understood. The server message
 * then names the parts and suggests wording, so it is shown on its own.
 */
export function nothingUnderstood(
  actions: CommandAction[],
  unapplied: CommandUnapplied[] = [],
): boolean {
  return (
    actions.length === 0 &&
    unapplied.every((part) => part.reason === "not_understood")
  );
}

/** One chip per part of the instruction: what was applied, then what was not. */
export function receiptChips(
  actions: CommandAction[],
  unapplied: CommandUnapplied[] = [],
): ReceiptChip[] {
  const chips: ReceiptChip[] = actions.map((action) =>
    action.changed === false
      ? { kind: "unchanged", text: `No change: ${action.summary}` }
      : { kind: "applied", text: action.summary },
  );
  for (const part of unapplied) {
    if (part.reason === "negated") {
      chips.push({ kind: "kept", text: `Left unchanged: ${part.text}` });
      continue;
    }
    if (part.reason === "needs_model" || part.reason === "failed") {
      chips.push({
        kind: "blocked",
        text: part.detail || `Couldn't do this part: ${part.text}`,
      });
      continue;
    }
    const hint = part.suggestion ? ` Try "${part.suggestion}".` : "";
    chips.push({
      kind: "not-understood",
      text: `Not understood: ${part.text}${hint ? "." : ""}${hint}`,
    });
  }
  return chips;
}
