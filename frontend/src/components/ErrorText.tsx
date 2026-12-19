interface ErrorTextProps {
  text: string;
  className?: string;
}

/** Renders "what happened" with the fix on a second, softer line. */
export default function ErrorText({ text, className = "" }: ErrorTextProps) {
  const [message, ...rest] = text.split("\n");
  const hint = rest.join(" ").trim();
  return (
    <span className={`min-w-0 leading-relaxed break-words ${className}`}>
      <span className="block font-medium">{message}</span>
      {hint && <span className="mt-0.5 block opacity-80">{hint}</span>}
    </span>
  );
}
