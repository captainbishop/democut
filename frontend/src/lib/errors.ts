/**
 * Errors shown to people, not developers: a short "what happened" line plus
 * an optional "how to fix it" line. The API sends both; network failures and
 * unexpected client errors fall back to plain wording here.
 */
export class ApiError extends Error {
  readonly hint: string;
  readonly code: string;
  readonly status: number;

  constructor(message: string, hint = "", code = "error", status = 0) {
    super(message);
    this.name = "ApiError";
    this.hint = hint;
    this.code = code;
    this.status = status;
  }
}

export const NETWORK_ERROR = new ApiError(
  "Can't reach DemoCut right now.",
  "Check your internet connection, then refresh the page.",
  "network",
);

/** Single string with the fix on its own line, for existing error state. */
export function errorText(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    return err.hint ? `${err.message}\n${err.hint}` : err.message;
  }
  if (err instanceof TypeError && /fetch|network|load failed/i.test(err.message)) {
    return `${NETWORK_ERROR.message}\n${NETWORK_ERROR.hint}`;
  }
  if (err instanceof Error && err.message && !looksTechnical(err.message)) {
    return err.message;
  }
  return fallback;
}

export function isSignInError(err: unknown): boolean {
  return err instanceof ApiError && err.status === 401;
}

function looksTechnical(message: string): boolean {
  return /undefined|null|NaN|\bat \w+ \(|TypeError|SyntaxError|JSON|Unexpected token|\{|\}/.test(
    message,
  );
}
