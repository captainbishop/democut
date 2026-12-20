import { useEffect, useState, type ReactNode } from "react";
import { useStudioLoading } from "../../lib/studioBus";

/** A grey block that stands in for content that is still loading. */
export function Skeleton({ className = "" }: { className?: string }) {
  return <span aria-hidden="true" className={`skeleton block ${className}`} />;
}

interface HandoffProps {
  /** True once the real content can be shown. */
  ready: boolean;
  /** Placeholders with the same shape as the content. */
  skeleton: ReactNode;
  className?: string;
  children: ReactNode;
}

/**
 * Shows a skeleton until the content is ready, then fades the content in
 * over it. Both sit in the same box, so nothing moves at the handoff.
 */
export function Handoff({ ready, skeleton, className = "", children }: HandoffProps) {
  const [keepSkeleton, setKeepSkeleton] = useState(!ready);

  useEffect(() => {
    if (!ready) {
      setKeepSkeleton(true);
      return;
    }
    const timer = window.setTimeout(() => setKeepSkeleton(false), 260);
    return () => window.clearTimeout(timer);
  }, [ready]);

  return (
    <div className={`handoff ${className}`} aria-busy={!ready || undefined}>
      {(keepSkeleton || !ready) && (
        <div data-shown={!ready} aria-hidden="true">
          {skeleton}
        </div>
      )}
      <div data-shown={ready}>{ready ? children : null}</div>
    </div>
  );
}

const TRANSCRIPT_LINES = [92, 78, 96, 64, 88, 72, 94, 58, 82, 90, 68, 76];

/**
 * The Studio drawn in placeholders: top bar, transcript, preview, inspector
 * and timeline. It covers the page while a project opens and fades away
 * once the real Studio is underneath.
 */
export function StudioSkeletonHost() {
  const message = useStudioLoading();
  const loading = message !== null;
  const [mounted, setMounted] = useState(loading);
  // The last message stays up while the skeleton fades.
  const [shown, setShown] = useState(message);

  useEffect(() => {
    if (message !== null) setShown(message);
  }, [message]);

  useEffect(() => {
    if (loading) {
      setMounted(true);
      return;
    }
    const timer = window.setTimeout(() => setMounted(false), 300);
    return () => window.clearTimeout(timer);
  }, [loading]);

  if (!mounted) return null;

  return (
    <div
      role="status"
      data-leaving={loading ? undefined : ""}
      className="studio-skeleton fixed inset-0 z-[60] flex flex-col bg-background"
    >
      <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border/80 px-3.5">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="hidden h-3 w-40 md:block" />
        <span className="flex-1" />
        <Skeleton className="h-6 w-28 rounded-full" />
        <Skeleton className="hidden h-7 w-16 sm:block" />
        <Skeleton className="h-8 w-20 rounded-lg" />
      </div>
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)_272px] xl:grid-cols-[310px_minmax(0,1fr)_310px]">
        <div className="hidden flex-col gap-3 border-r border-zinc-800/80 p-4 lg:flex">
          <Skeleton className="h-3 w-20" />
          <div className="flex gap-1.5">
            <Skeleton className="h-7 w-20 rounded-lg" />
            <Skeleton className="h-7 w-16 rounded-lg" />
            <Skeleton className="h-7 w-16 rounded-lg" />
          </div>
          <div className="mt-2 space-y-3.5">
            {TRANSCRIPT_LINES.map((width, index) => (
              <div key={index} style={{ width: `${width}%` }}>
                <Skeleton className="h-3.5" />
              </div>
            ))}
          </div>
        </div>
        <div className="relative flex min-h-0 items-center justify-center p-6 pb-20">
          <Skeleton className="aspect-video w-full max-w-3xl rounded-xl" />
          <span className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-border bg-card/90 px-3 py-1 text-[11.5px] text-muted-foreground">
            {shown ?? "Opening the Studio…"}
          </span>
          <Skeleton className="absolute bottom-3 left-1/2 h-[50px] w-[min(430px,calc(100%-24px))] -translate-x-1/2 rounded-2xl" />
        </div>
        <div className="hidden flex-col gap-4 border-l border-zinc-800/80 p-3.5 lg:flex">
          <div className="flex gap-1">
            {[0, 1, 2, 3, 4].map((tab) => (
              <Skeleton key={tab} className="h-11 flex-1 rounded-lg" />
            ))}
          </div>
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-8 rounded-lg" />
          <Skeleton className="h-3 w-20" />
          <div className="grid grid-cols-4 gap-1.5">
            {[0, 1, 2, 3, 4, 5, 6, 7].map((swatch) => (
              <Skeleton key={swatch} className="h-8 rounded-lg" />
            ))}
          </div>
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-full" />
        </div>
      </div>
      <div className="shrink-0 border-t border-zinc-900 px-4 py-2">
        <Skeleton className="h-9 rounded-lg" />
      </div>
      <div className="shrink-0 border-t border-zinc-800/80 px-4 pb-3 pt-2">
        <Skeleton className="mb-2 h-3 w-48" />
        <Skeleton className="h-20 rounded-xl" />
      </div>
    </div>
  );
}
