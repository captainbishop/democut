import { useEffect, useRef, type ReactNode } from "react";

interface PopBadgeProps {
  /** The badge pops when this changes. */
  value: string | number;
  children?: ReactNode;
  className?: string;
  title?: string;
}

/** A count that gives a small pop when its value changes. */
export default function PopBadge({ value, children, className = "", title }: PopBadgeProps) {
  const ref = useRef<HTMLSpanElement | null>(null);
  const previous = useRef(value);

  useEffect(() => {
    if (previous.current === value) return;
    previous.current = value;
    const el = ref.current;
    if (!el) return;
    el.removeAttribute("data-pop");
    // Reading a layout value restarts the animation when values change back to back.
    void el.offsetWidth;
    el.setAttribute("data-pop", "");
  }, [value]);

  return (
    <span
      ref={ref}
      title={title}
      onAnimationEnd={(event) => event.currentTarget.removeAttribute("data-pop")}
      className={`badge-pop ${className}`}
    >
      {children ?? value}
    </span>
  );
}
