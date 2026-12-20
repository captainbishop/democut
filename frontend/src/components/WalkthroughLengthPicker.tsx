import {
  WALKTHROUGH_LENGTHS,
  formatWalkthroughLength,
  type WalkthroughLength,
} from "../lib/format";
import PillTabs from "./motion/PillTabs";

interface WalkthroughLengthPickerProps {
  value: WalkthroughLength;
  onChange: (value: WalkthroughLength) => void;
  disabled?: boolean;
  className?: string;
}

/** Segmented radio group for how long the finished walkthrough should run. */
export default function WalkthroughLengthPicker({
  value,
  onChange,
  disabled = false,
  className = "",
}: WalkthroughLengthPickerProps) {
  return (
    <div
      title="About how long the finished walkthrough should run"
      className={`flex min-w-0 items-center gap-2 ${className}`}
    >
      <span
        aria-hidden="true"
        className="shrink-0 text-[12px] text-muted-foreground"
      >
        Length
      </span>
      <PillTabs
        kind="radio"
        tone="solid"
        label="Walkthrough length"
        options={WALKTHROUGH_LENGTHS.map((option) => ({
          value: option,
          label: formatWalkthroughLength(option),
        }))}
        value={value}
        onChange={onChange}
        disabled={disabled}
        className="min-w-0 flex-1 sm:flex-none"
        optionClassName="flex-1 rounded-lg px-1.5 py-1 text-[12px] whitespace-nowrap tabular-nums sm:flex-none sm:px-2.5"
      />
    </div>
  );
}
