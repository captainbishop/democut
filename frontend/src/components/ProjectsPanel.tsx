import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { AlertCircle, Loader2, Search, Trash2, X } from "lucide-react";
import type { ProjectSummary } from "../api/client";
import { formatClock } from "../lib/format";
import {
  PROJECT_FILTER_THRESHOLD,
  countLabel,
  filterProjects,
  formatProjectDate,
  sortProjectsNewestFirst,
} from "../lib/projects";
import ErrorText from "./ErrorText";

interface ProjectsPanelProps {
  open: boolean;
  projects: ProjectSummary[];
  /** Signed-in user's name for the title, or null on a local instance. */
  ownerName: string | null;
  /** Opening a project waits while another job runs. */
  busy: boolean;
  onClose: () => void;
  onOpenProject: (projectId: string) => void;
  /** Resolves with a message when the delete failed, otherwise null. */
  onDeleteProject: (projectId: string) => Promise<string | null>;
  /** The control that opens the panel. Focus goes back to it on close. */
  triggerRef: RefObject<HTMLElement>;
  /** Gets focus on close when the trigger is no longer on the page. */
  fallbackFocusRef: RefObject<HTMLElement>;
}

const CLOSE_MS = 160;
const FOCUSABLE =
  'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])';
// Matches nothing, so focus lands on the panel itself.
const NO_ROW = "[data-no-row]";
const FOCUS_RING =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-foreground/60";

function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export default function ProjectsPanel({
  open,
  projects,
  ownerName,
  busy,
  onClose,
  onOpenProject,
  onDeleteProject,
  triggerRef,
  fallbackFocusRef,
}: ProjectsPanelProps) {
  const titleId = useId();
  const [wasOpen, setWasOpen] = useState(open);
  const [closing, setClosing] = useState(false);
  const [query, setQuery] = useState("");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<{
    projectId: string;
    message: string;
  } | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  // Selector of the control to focus once the list has re-rendered.
  const focusAfterRenderRef = useRef<string | null>(null);

  const sorted = useMemo(() => sortProjectsNewestFirst(projects), [projects]);
  const visible = useMemo(() => filterProjects(sorted, query), [sorted, query]);
  const showFilter = projects.length > PROJECT_FILTER_THRESHOLD;
  const filtering = query.trim().length > 0;

  // Set while rendering so the panel stays in place for its closing animation.
  if (open !== wasOpen) {
    setWasOpen(open);
    setClosing(!open && !prefersReducedMotion());
  }

  useEffect(() => {
    if (!closing) return;
    const timer = window.setTimeout(() => setClosing(false), CLOSE_MS);
    return () => window.clearTimeout(timer);
  }, [closing]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setConfirmId(null);
    setDeleteError(null);
    panelRef.current?.focus();

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
      (triggerRef.current ?? fallbackFocusRef.current)?.focus();
    };
  }, [open, triggerRef, fallbackFocusRef]);

  useEffect(() => {
    const selector = focusAfterRenderRef.current;
    if (!selector) return;
    focusAfterRenderRef.current = null;
    const target = panelRef.current?.querySelector<HTMLElement>(selector);
    (target ?? panelRef.current)?.focus();
  });

  const cancelConfirm = useCallback(() => {
    setConfirmId((current) => {
      if (current) {
        focusAfterRenderRef.current = `[data-delete="${CSS.escape(current)}"]`;
      }
      return null;
    });
  }, []);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      const panel = panelRef.current;
      if (!panel) return;

      if (event.key === "Escape") {
        event.preventDefault();
        if (confirmId && !deletingId) cancelConfirm();
        else if (!deletingId) onClose();
        return;
      }

      if (event.key !== "Tab") return;
      const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (items.length === 0) {
        event.preventDefault();
        panel.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      const outside = !panel.contains(active);
      if (event.shiftKey) {
        if (outside || active === first || active === panel) {
          event.preventDefault();
          last.focus();
        }
      } else if (outside || active === last) {
        event.preventDefault();
        first.focus();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, confirmId, deletingId, cancelConfirm, onClose]);

  if (!open && !closing) return null;

  function requestDelete(projectId: string) {
    setDeleteError(null);
    setConfirmId(projectId);
    focusAfterRenderRef.current = `[data-cancel="${CSS.escape(projectId)}"]`;
  }

  async function confirmDelete(projectId: string) {
    if (deletingId) return;
    const index = visible.findIndex((item) => item.projectId === projectId);
    const neighbour = visible[index + 1] ?? visible[index - 1] ?? null;
    setDeletingId(projectId);
    const message = await onDeleteProject(projectId);
    setDeletingId(null);
    setConfirmId(null);
    if (message) {
      setDeleteError({ projectId, message });
      focusAfterRenderRef.current = `[data-delete="${CSS.escape(projectId)}"]`;
      return;
    }
    // The deleted row is gone, so focus moves to the row that took its place.
    focusAfterRenderRef.current = neighbour
      ? `[data-open="${CSS.escape(neighbour.projectId)}"]`
      : NO_ROW;
  }

  const title = ownerName ? `${ownerName}'s projects` : "Projects";
  const summary = filtering
    ? `${visible.length} of ${projects.length}`
    : countLabel(projects.length, "project");

  return (
    <div
      data-closing={closing || undefined}
      className={`sheet-backdrop fixed inset-0 z-50 flex items-end justify-end bg-black/50 backdrop-blur-[2px] sm:items-stretch ${
        closing ? "pointer-events-none" : ""
      }`}
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget || deletingId) return;
        // Keeps the press from pulling focus off the trigger once the panel closes.
        event.preventDefault();
        onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        data-closing={closing || undefined}
        className={`sheet-panel flex w-full flex-col overflow-hidden rounded-t-2xl border-t border-border bg-card text-card-foreground shadow-2xl outline-none sm:h-full sm:max-h-none sm:w-[400px] sm:rounded-none sm:border-l sm:border-t-0 ${
          showFilter ? "h-[85dvh]" : "max-h-[85dvh]"
        }`}
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border/80 py-3 pl-5 pr-3">
          <div className="min-w-0">
            <h2
              id={titleId}
              className="truncate text-sm font-semibold tracking-tight text-foreground"
            >
              {title}
            </h2>
            <p
              aria-live="polite"
              className="mt-0.5 text-[11px] tabular-nums text-muted-foreground"
            >
              {summary}
            </p>
          </div>
          <button
            type="button"
            data-panel-close
            onClick={onClose}
            title="Close"
            aria-label="Close projects"
            className={`studio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground pointer-coarse:h-10 pointer-coarse:w-10 ${FOCUS_RING}`}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {showFilter && (
          <div className="shrink-0 border-b border-border/80 px-4 py-3">
            <div className="flex h-9 items-center gap-2 rounded-xl border border-border bg-background/75 pl-3 pr-1 transition-colors focus-within:border-foreground/40 pointer-coarse:h-11 pointer-coarse:pr-0.5">
              <Search className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <input
                type="text"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Filter by name"
                aria-label="Filter projects by name"
                autoComplete="off"
                spellCheck={false}
                className="h-full min-w-0 flex-1 bg-transparent text-[13px] text-foreground outline-none placeholder:text-muted-foreground/60 pointer-coarse:text-base"
              />
              {query.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    focusAfterRenderRef.current = "input";
                  }}
                  aria-label="Clear filter"
                  className={`studio-btn flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground pointer-coarse:h-10 pointer-coarse:w-10 ${FOCUS_RING}`}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        )}

        {visible.length > 0 ? (
          <ul className="scrollbar-thin min-h-0 flex-1 divide-y divide-border/70 overflow-y-auto overscroll-contain pb-[env(safe-area-inset-bottom)]">
            {visible.map((project) => {
              const confirming = confirmId === project.projectId;
              const deleting = deletingId === project.projectId;
              const date = formatProjectDate(project.updatedAt);
              const failed =
                deleteError?.projectId === project.projectId
                  ? deleteError.message
                  : null;

              if (confirming) {
                return (
                  <li key={project.projectId} className="bg-secondary/40 px-5 py-3">
                    <div
                      title={project.filename}
                      className="truncate text-[13px] font-medium text-foreground"
                    >
                      {project.filename}
                    </div>
                    <p className="mt-1 text-[11.5px] leading-relaxed text-muted-foreground">
                      Delete this project? You can't undo this.
                    </p>
                    <div className="mt-2.5 flex items-center justify-end gap-2">
                      <button
                        type="button"
                        data-cancel={project.projectId}
                        disabled={deleting}
                        onClick={cancelConfirm}
                        className={`studio-btn h-8 rounded-lg border border-border bg-card px-3 text-[12px] font-medium text-foreground hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:h-10 pointer-coarse:px-4 ${FOCUS_RING}`}
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={deleting}
                        onClick={() => void confirmDelete(project.projectId)}
                        className={`studio-btn flex h-8 items-center gap-1.5 rounded-lg bg-destructive px-3 text-[12px] font-semibold text-destructive-foreground hover:bg-destructive/90 disabled:cursor-not-allowed disabled:opacity-70 pointer-coarse:h-10 pointer-coarse:px-4 ${FOCUS_RING}`}
                      >
                        {deleting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                        {deleting ? "Deleting…" : "Delete"}
                      </button>
                    </div>
                  </li>
                );
              }

              return (
                <li key={project.projectId}>
                  <div className="flex items-center">
                    <button
                      type="button"
                      data-open={project.projectId}
                      disabled={busy}
                      onClick={() => {
                        onOpenProject(project.projectId);
                        onClose();
                      }}
                      className={`min-w-0 flex-1 py-3 pl-5 pr-2 text-left transition-colors duration-150 hover:bg-secondary/50 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:ring-inset ${FOCUS_RING}`}
                    >
                      <span className="flex items-baseline justify-between gap-3">
                        <span
                          title={project.filename}
                          className="min-w-0 truncate text-[13px] font-medium text-foreground"
                        >
                          {project.filename}
                        </span>
                        {date && (
                          <span
                            title={new Date(project.updatedAt * 1000).toLocaleString()}
                            className="shrink-0 text-[11px] text-muted-foreground"
                          >
                            {date}
                          </span>
                        )}
                      </span>
                      <span className="mt-1 block text-[11px] tabular-nums text-muted-foreground">
                        <span className="text-foreground/85">
                          {formatClock(project.duration)}{" "}
                          <span aria-hidden="true">→</span>
                          <span className="sr-only">to</span>{" "}
                          {formatClock(project.editedDuration)}
                        </span>
                        {" · "}
                        {countLabel(project.cutCount, "cut")}
                        {" · "}
                        {countLabel(project.zoomCount, "zoom")}
                      </span>
                    </button>
                    <button
                      type="button"
                      data-delete={project.projectId}
                      aria-label={`Delete ${project.filename}`}
                      onClick={() => requestDelete(project.projectId)}
                      className={`studio-btn mr-3 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-rose-300 pointer-coarse:h-10 pointer-coarse:w-10 ${FOCUS_RING}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  {failed && (
                    <div
                      role="alert"
                      className="mx-5 mb-3 flex items-start gap-2 rounded-lg border border-rose-500/30 bg-rose-950/35 px-3 py-2 text-[11.5px] text-rose-200"
                    >
                      <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400" />
                      <ErrorText text={failed} />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <div
            role="status"
            className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-6 py-12 text-center"
          >
            {filtering ? (
              <>
                <p className="max-w-full break-words text-[13px] text-muted-foreground">
                  No projects match "{query.trim()}".
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    focusAfterRenderRef.current = "input";
                  }}
                  className={`studio-btn h-8 rounded-lg border border-border bg-card px-3 text-[12px] font-medium text-foreground hover:bg-secondary pointer-coarse:h-10 pointer-coarse:px-4 ${FOCUS_RING}`}
                >
                  Clear filter
                </button>
              </>
            ) : (
              <p className="text-[13px] text-muted-foreground">
                No projects yet. Anything you record, upload or generate is saved here.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
