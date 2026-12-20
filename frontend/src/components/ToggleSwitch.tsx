interface ToggleSwitchProps {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  title?: string;
  disabled?: boolean;
}

/**
 * Flat-matte zinc toggle shared across the studio and modals. While it is
 * pressed the thumb stretches toward the other side, and on release it
 * travels there and settles with a small overshoot.
 */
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
      className={`relative h-5 w-9 transition-colors duration-150 shrink-0 rounded-full after:absolute after:content-[''] disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:after:-inset-x-0.5 pointer-coarse:after:-inset-y-2.5 ${
        checked ? "bg-zinc-100" : "bg-zinc-800"
      }`}
    >
      <span
        className="toggle-thumb absolute left-0.5 top-0.5 h-4 rounded-full"
        style={{
          backgroundColor: checked ? "var(--color-zinc-950)" : "var(--color-zinc-400)",
        }}
      />
    </button>
  );
}
