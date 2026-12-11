import type { ChannelVocabulary } from "@/features/coverage/api/coverage";
import { FieldSelect } from "@/features/coverage/components/FieldSelect";
import { quantityOptions, type SelectOption } from "@/features/coverage/lib/vocabulary";

interface QuantitySelectProps {
  readonly vocabulary: ChannelVocabulary;
  readonly role: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
}

const PLACEHOLDER: SelectOption = { value: "", label: "Choose a quantity", disabled: true };

/**
 * Quantities the chosen role allows. The empty choice exists only for roles
 * the vocabulary lists in `roles_without_quantity`. When no quantity is chosen
 * yet for a role that needs one, a disabled placeholder shows that, so the
 * select never displays an option the state does not hold.
 */
export function QuantitySelect({ vocabulary, role, value, onChange }: QuantitySelectProps) {
  const options = quantityOptions(vocabulary, role);
  const needsPlaceholder = !options.some((o) => o.value === value);
  return (
    <FieldSelect
      label="Quantity"
      testId="edit-quantity"
      value={needsPlaceholder ? "" : value}
      options={needsPlaceholder ? [PLACEHOLDER, ...options] : options}
      onChange={onChange}
    />
  );
}
