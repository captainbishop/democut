import {
  CURSOR_LOOK,
  cursorShape,
  type CursorPart,
} from "../engine/pointer";
import type { CursorShape } from "../types/edl";

interface CursorGlyphProps {
  shape: CursorShape;
  color: string;
  outline: string;
}

/** One part of a shape, widened by `grow` on every side when it is the outline. */
function Part({
  part,
  color,
  grow,
}: {
  part: CursorPart;
  color: string;
  grow: number;
}) {
  const edge =
    grow > 0
      ? { stroke: color, strokeWidth: 2 * grow, strokeLinejoin: "round" as const }
      : {};
  switch (part.type) {
    case "poly":
      return (
        <polygon
          points={part.points.map((point) => point.join(",")).join(" ")}
          fill={color}
          {...edge}
        />
      );
    case "line":
      return (
        <line
          x1={part.x1}
          y1={part.y1}
          x2={part.x2}
          y2={part.y2}
          stroke={color}
          strokeWidth={part.width + 2 * grow}
          strokeLinecap="round"
        />
      );
    case "rect":
      return (
        <rect
          x={part.x}
          y={part.y}
          width={part.w}
          height={part.h}
          rx={part.r}
          fill={color}
          {...edge}
        />
      );
    case "disc":
      return <circle cx={part.cx} cy={part.cy} r={part.r + grow} fill={color} />;
    case "ring":
      return (
        <circle
          cx={part.cx}
          cy={part.cy}
          r={part.r}
          fill="none"
          stroke={color}
          strokeWidth={part.width + 2 * grow}
        />
      );
  }
}

/**
 * The cursor as SVG shapes, in units of the cursor height with the hotspot
 * at the origin. The export draws the same parts from the same table.
 */
export default function CursorGlyph({ shape, color, outline }: CursorGlyphProps) {
  const parts = cursorShape(shape).parts;
  return (
    <>
      {parts.map((part, index) => (
        <Part
          key={`outline-${index}`}
          part={part}
          color={outline}
          grow={CURSOR_LOOK.outline.width}
        />
      ))}
      {parts.map((part, index) => (
        <Part key={`fill-${index}`} part={part} color={color} grow={0} />
      ))}
    </>
  );
}
