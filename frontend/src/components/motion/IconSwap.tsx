import type { ReactNode } from "react";

interface IconSwapProps<K extends string> {
  /** Which of the icons to show. */
  shown: K;
  icons: Record<K, ReactNode>;
  className?: string;
}

/** Icons stacked in one box. Changing which is shown cross-fades them with a slight blur. */
export default function IconSwap<K extends string>({
  shown,
  icons,
  className = "",
}: IconSwapProps<K>) {
  return (
    <span aria-hidden="true" className={`icon-swap ${className}`}>
      {(Object.keys(icons) as K[]).map((key) => (
        <span key={key} data-shown={key === shown} className="inline-flex">
          {icons[key]}
        </span>
      ))}
    </span>
  );
}
