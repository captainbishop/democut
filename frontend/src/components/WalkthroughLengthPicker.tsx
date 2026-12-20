import {
  WALKTHROUGH_LENGTHS,
  formatWalkthroughLength,
  type WalkthroughLength,
} from "../lib/format";
import ChipChoice from "./ChipChoice";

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
    <ChipChoice
      label="Length"
      options={WALKTHROUGH_LENGTHS.map((option) => ({
        value: option,
        label: formatWalkthroughLength(option),
        hint: "About how long the finished walkthrough should run",
      }))}
      value={value}
      onChange={onChange}
      disabled={disabled}
      className={className}
    />
  );
}
