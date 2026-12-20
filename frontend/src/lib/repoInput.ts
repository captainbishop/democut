const PATH_START = /^(\/|\.\/|\.\.\/|~|\.\\|\.\.\\|[a-zA-Z]:[\\/])/;

/**
 * A message when the repo or link field cannot be right, otherwise null.
 * It only catches what no source accepts, and leaves the real check to the
 * server: a folder path may contain spaces, so those pass.
 */
export function repoInputProblem(text: string): string | null {
  const value = text.trim();
  if (!value) return "Paste a GitHub repo (owner/repo) or a live https:// link.";
  if (/\s/.test(value) && !PATH_START.test(value)) {
    return "A repo or link has no spaces. Use owner/repo or a full https:// address.";
  }
  if (/^https?:\/\/?$/i.test(value)) {
    return "That link is missing its address. Paste the full https:// link.";
  }
  return null;
}

/** A message when the optional live link is not a full web address, otherwise null. */
export function liveUrlProblem(text: string): string | null {
  const value = text.trim();
  if (!value) return null;
  if (!/^https?:\/\/[^\s/]+\.[^\s]+$/i.test(value) && !/^https?:\/\/localhost(:\d+)?(\/\S*)?$/i.test(value)) {
    return "Paste the full address, starting with https://.";
  }
  return null;
}
