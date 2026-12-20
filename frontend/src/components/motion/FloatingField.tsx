import {
  forwardRef,
  type InputHTMLAttributes,
  type ReactNode,
  type TextareaHTMLAttributes,
} from "react";

interface SharedProps {
  /** The label, which rests inside the field and floats up when it is used. */
  label: string;
  /** An example shown once the field has focus and is still empty. */
  hint?: string;
  icon?: ReactNode;
  trailing?: ReactNode;
  invalid?: boolean;
  /** Id of the element that holds the error message. */
  describedBy?: string;
  className?: string;
  inputClassName?: string;
}

type FloatingFieldProps = SharedProps &
  Omit<InputHTMLAttributes<HTMLInputElement>, "placeholder" | "className">;

const SHELL =
  "float-field flex items-center gap-2 rounded-xl border bg-background/75 px-3 transition-colors";

function tone(invalid: boolean | undefined): string {
  return invalid
    ? "border-rose-400/70 focus-within:border-rose-400"
    : "border-border focus-within:border-foreground/40";
}

/** A text field whose label sits inside it until it is focused or filled. */
export const FloatingField = forwardRef<HTMLInputElement, FloatingFieldProps>(
  function FloatingField(
    {
      label,
      hint,
      icon,
      trailing,
      invalid,
      describedBy,
      className = "",
      inputClassName = "",
      ...input
    },
    ref,
  ) {
    return (
      <label className={`${SHELL} h-12 ${tone(invalid)} ${className}`}>
        {icon}
        <span className="relative h-full min-w-0 flex-1">
          <input
            ref={ref}
            {...input}
            placeholder={hint ?? " "}
            aria-invalid={invalid || undefined}
            aria-describedby={describedBy}
            className={`float-input h-full w-full bg-transparent pt-3.5 text-[13px] text-foreground outline-none disabled:opacity-50 pointer-coarse:text-base ${inputClassName}`}
          />
          <span className="float-label text-[13px]">{label}</span>
        </span>
        {trailing}
      </label>
    );
  },
);

type FloatingAreaProps = SharedProps &
  Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "placeholder" | "className">;

/** The same field for longer text. */
export const FloatingArea = forwardRef<HTMLTextAreaElement, FloatingAreaProps>(
  function FloatingArea(
    { label, hint, invalid, describedBy, className = "", inputClassName = "", ...area },
    ref,
  ) {
    return (
      <label data-multiline="" className={`${SHELL} items-stretch ${tone(invalid)} ${className}`}>
        <span className="relative min-w-0 flex-1">
          <textarea
            ref={ref}
            {...area}
            placeholder={hint ?? " "}
            aria-invalid={invalid || undefined}
            aria-describedby={describedBy}
            className={`float-input scrollbar-thin block w-full resize-none bg-transparent pb-2.5 pt-6 text-[13px] leading-relaxed text-foreground outline-none disabled:opacity-50 pointer-coarse:text-base ${inputClassName}`}
          />
          <span className="float-label text-[13px]">{label}</span>
        </span>
      </label>
    );
  },
);
