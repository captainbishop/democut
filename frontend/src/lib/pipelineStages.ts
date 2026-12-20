/** Pipeline messages that mean the Studio is about to open with a finished project. */
export const OPENING_PROJECT = "Opening project…";
export const LOADING_SAMPLE = "Loading sample demo…";
export const ANALYZING_SAMPLE = "Analyzing sample recording…";

export function isOpeningStudio(pipeline: string | null): boolean {
  return (
    pipeline === OPENING_PROJECT ||
    pipeline === LOADING_SAMPLE ||
    pipeline === ANALYZING_SAMPLE
  );
}
