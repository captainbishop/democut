export interface ReceiptTarget {
  /** The inspector tab to show, when the change lives in the inspector. */
  tab?: string;
  /** The control on that tab to point at. */
  control?: string;
  /** True when the change shows on the timeline and in the transcript. */
  timeline?: boolean;
}

const RULES: Array<[RegExp, ReceiptTarget]> = [
  [/caption/, { tab: "captions", control: "captions.style" }],
  [/cursor|pointer/, { tab: "cursor", control: "cursor" }],
  [/theme/, { tab: "theme", control: "theme" }],
  [/look|grade|color_adjust/, { tab: "look", control: "look" }],
  [/aspect/, { tab: "frame", control: "aspectRatio" }],
  [/backdrop|background/, { tab: "frame", control: "backdrop" }],
  [/framing|padding|corner|shadow/, { tab: "frame", control: "padding" }],
  [/silence_threshold/, { tab: "pacing", control: "silenceThreshold" }],
  [/pause|silence|speed/, { tab: "pacing", control: "silenceMode" }],
  [/target|duration/, { tab: "pacing", control: "targetDurationSec" }],
  [/zoom|camera/, { tab: "camera", control: "zooms", timeline: true }],
  [/chapter/, { tab: "chapters", control: "chapters", timeline: true }],
  [/cut|restore|tighten|pacing|word|narrat|rewrite|voice/, { timeline: true }],
];

/** Where in the Studio the result of a command tool can be seen. */
export function receiptTarget(tool: string): ReceiptTarget | null {
  const name = tool.toLowerCase();
  for (const [pattern, target] of RULES) {
    if (pattern.test(name)) return target;
  }
  return null;
}
