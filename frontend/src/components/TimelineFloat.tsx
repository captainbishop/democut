import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { clamp } from "../lib/format";

interface TimelineFloatProps {
  /** Where the middle of the element should sit, in pixels from the left. */
  x: number;
  viewportWidth: number;
  className?: string;
  role?: string;
  label?: string;
  children: ReactNode;
}

const EDGE_GAP = 4;

/** Button style shared by the bars that float over the timeline. */
export const FLOAT_BUTTON_CLASS =
  "studio-btn flex h-5 items-center gap-1 rounded-md px-1.5 text-[10.5px] font-medium text-zinc-200 hover:bg-zinc-800 hover:text-zinc-50 transition-colors";

/** Centres its children on `x` and keeps them inside the timeline viewport. */
export default function TimelineFloat({
  x,
  viewportWidth,
  className = "",
  role,
  label,
  children,
}: TimelineFloatProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);

  useLayoutEffect(() => {
    const measured = ref.current?.offsetWidth ?? 0;
    if (measured !== width) setWidth(measured);
  });

  const left = clamp(
    x - width / 2,
    EDGE_GAP,
    Math.max(EDGE_GAP, viewportWidth - width - EDGE_GAP),
  );

  return (
    <div
      ref={ref}
      role={role}
      aria-label={label}
      className={`absolute ${className}`}
      style={{ left }}
    >
      {children}
    </div>
  );
}
