import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { AlertCircle, Loader2, Trash2, X } from "lucide-react";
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
import { rubberBand, sampleVelocity, type MotionSample } from "../lib/motion/spring";
import { GlideRow, usePresence } from "./motion/Glide";
import HoldToConfirm from "./motion/HoldToConfirm";
import { useScrollMemory } from "./motion/hooks";
import SearchExpand from "./motion/SearchExpand";
import { Handoff, Skeleton } from "./motion/Skeleton";
import useSheetSpring from "./motion/useSheetSpring";

interface ProjectsPanelProps {
  open: boolean;
  projects: ProjectSummary[];
  /** True until the list has arrived, to show placeholders in its shape. */
  loading?: boolean;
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
  loading = false,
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
  const listRef = useRef<HTMLUListElement | null>(null);
  // On a phone the sheet can be dragged down by its grabber to close it.
  const [dragY, setDragY] = useState<number | null>(null);
  const sheetDrag = useRef<{ startY: number; samples: MotionSample[] } | null>(null);
  const draggedShut = useRef(false);
  const spring = useSheetSpring();
  // Selector of the control to focus once the list has re-rendered.
  const focusAfterRenderRef = useRef<string | null>(null);

  const sorted = useMemo(() => sortProjectsNewestFirst(projects), [projects]);
  const visible = useMemo(() => filterProjects(sorted, query), [sorted, query]);
  const showFilter = projects.length > PROJECT_FILTER_THRESHOLD;
  const filtering = query.trim().length > 0;
  const rows = usePresence(visible, (project) => project.projectId);
  useScrollMemory(listRef, open ? "projects" : null, rows.length > 0);

  // Set while rendering so the panel stays in place for its closing animation.
  if (open !== wasOpen) {
    setWasOpen(open);
    // A sheet dragged off the screen has already left. It needs no closing animation.
    setClosing(!open && !prefersReducedMotion() && !draggedShut.current);
    draggedShut.current = false;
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
        focusAfterRenderRef.current = `[data-delete="${CSS.escape(current)}"] button`;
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
      focusAfterRenderRef.current = `[data-delete="${CSS.escape(projectId)}"] button`;
      return;
    }
    // The deleted row is gone, so focus moves to the row that took its place.
    focusAfterRenderRef.current = neighbour
      ? `[data-open="${CSS.escape(neighbour.projectId)}"]`
      : NO_ROW;
  }

  function endSheetDrag() {
    const state = sheetDrag.current;
    sheetDrag.current = null;
    if (!state || dragY === null) return;
    const height = panelRef.current?.offsetHeight ?? 400;
    const velocity = sampleVelocity(state.samples);
    const closes = dragY + velocity * 0.18 > height * 0.35;
    spring.run(
      dragY,
      closes ? height : 0,
      velocity,
      setDragY,
      () => {
        if (closes) {
          draggedShut.current = true;
          onClose();
        }
        setDragY(null);
      },
    );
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
        style={
          dragY !== null
            ? { transform: `translateY(${dragY}px)`, animation: "none" }
            : undefined
        }
        className={`sheet-panel flex w-full flex-col overflow-hidden rounded-t-2xl border-t border-border bg-card text-card-foreground shadow-2xl outline-none sm:h-full sm:max-h-none sm:w-[400px] sm:rounded-none sm:border-l sm:border-t-0 ${
          showFilter || loading ? "h-[85dvh]" : "max-h-[85dvh]"
        }`}
      >
        <div
          aria-hidden="true"
          onPointerDown={(event) => {
            if (event.button !== 0 || deletingId) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            spring.stop();
            sheetDrag.current = { startY: event.clientY - (dragY ?? 0), samples: [] };
          }}
          onPointerMove={(event) => {
            const state = sheetDrag.current;
            if (!state) return;
            state.samples.push({ t: event.timeStamp, x: event.clientY });
            if (state.samples.length > 8) state.samples.shift();
            // Downward it follows the finger. Upward it resists.
            setDragY(rubberBand(event.clientY - state.startY, 0, 4000, 36));
          }}
          onPointerUp={endSheetDrag}
          onPointerCancel={endSheetDrag}
          className="flex h-5 shrink-0 cursor-grab touch-none items-center justify-center active:cursor-grabbing sm:hidden"
        >
          <span className="h-1 w-9 rounded-full bg-foreground/20" />
        </div>
        <div className="relative flex shrink-0 items-center justify-between gap-3 border-b border-border/80 py-3 pl-5 pr-3 max-sm:pt-1">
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
          <div className="flex shrink-0 items-center gap-1">
            {showFilter && (
              <SearchExpand
                value={query}
                onChange={setQuery}
                label="Filter projects by name"
                placeholder="Filter by name"
                // Opens over the title, up to the close button, so the list below stays put.
                openWidth="calc(100% - 4rem)"
                className="absolute right-[3.25rem] top-1/2 -translate-y-1/2 bg-card max-sm:top-[calc(50%-0.25rem)]"
              />
            )}
            {showFilter && <span aria-hidden="true" className="w-7 pointer-coarse:w-10" />}
            <button
              type="button"
              data-panel-close
              onClick={onClose}
              title="Close"
              aria-label="Close projects"
              className={`studio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-foreground pointer-coarse:h-11 pointer-coarse:w-11 ${FOCUS_RING}`}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {loading ? (
          <Handoff
            ready={false}
            className="min-h-0 flex-1"
            skeleton={
              <div className="divide-y divide-border/70">
                {[68, 52, 74, 46, 60, 56].map((width, index) => (
                  <div key={index} className="space-y-2.5 px-5 py-3.5">
                    <div className="flex items-center justify-between gap-3">
                      <Skeleton className="h-3.5" />
                      <Skeleton className="h-3 w-12" />
                    </div>
                    <div style={{ width: `${width}%` }}>
                      <Skeleton className="h-3" />
                    </div>
                  </div>
                ))}
              </div>
            }
          >
            {null}
          </Handoff>
        ) : rows.length > 0 ? (
          <ul
            ref={listRef}
            className="stagger scrollbar-thin min-h-0 flex-1 divide-y divide-border/70 overflow-y-auto overscroll-contain pb-[env(safe-area-inset-bottom)]"
          >
            {rows.map(({ item: project, leaving, entering }) => {
              const confirming = confirmId === project.projectId;
              const deleting = deletingId === project.projectId;
              const date = formatProjectDate(project.updatedAt);
              const failed =
                deleteError?.projectId === project.projectId
                  ? deleteError.message
                  : null;

              if (confirming) {
                return (
                  <GlideRow as="li" key={project.projectId} leaving={leaving}>
                    <div className="bg-secondary/40 px-5 py-3">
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
                    </div>
                  </GlideRow>
                );
              }

              return (
                <GlideRow as="li" key={project.projectId} leaving={leaving} entering={entering}>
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
                    {/* Holding deletes at once. A plain press asks first. */}
                    <span data-delete={project.projectId} className="mr-3 flex">
                      <HoldToConfirm
                        label={`Delete ${project.filename}`}
                        title="Hold to delete, or press to be asked first"
                        disabled={deletingId !== null}
                        onConfirm={() => void confirmDelete(project.projectId)}
                        onShortPress={() => requestDelete(project.projectId)}
                        className={`studio-btn flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary hover:text-rose-300 pointer-coarse:h-11 pointer-coarse:w-11 ${FOCUS_RING}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </HoldToConfirm>
                    </span>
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
                </GlideRow>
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
