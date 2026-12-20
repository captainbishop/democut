interface ToggleSwitchProps {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  title?: string;
  disabled?: boolean;
}

/** Flat-matte zinc toggle shared across the studio and modals. */
export default function ToggleSwitch({
  checked,
  onChange,
  label,
  title,
  disabled = false,
}: ToggleSwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      title={title}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      // The ::after box widens the tap area to 40px on a touch screen
      // without changing how the switch looks.
      className={`studio-btn relative h-5 w-9 shrink-0 rounded-full after:absolute after:content-[''] disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:after:-inset-x-0.5 pointer-coarse:after:-inset-y-2.5 ${
        checked ? "bg-zinc-100" : "bg-zinc-800"
      }`}
    >
      <span
        className="absolute left-0.5 top-0.5 h-4 w-4 rounded-full"
        style={{
          backgroundColor: checked ? "var(--color-zinc-950)" : "var(--color-zinc-400)",
          transform: checked ? "translateX(16px)" : "translateX(0)",
          transition: "transform 150ms cubic-bezier(0.23, 1, 0.32, 1)",
        }}
      />
    </button>
  );
}
