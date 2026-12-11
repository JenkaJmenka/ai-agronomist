import type { ChannelVocabulary } from "@/features/coverage/api/coverage";
import { FieldSelect } from "@/features/coverage/components/FieldSelect";
import { quantityOptions } from "@/features/coverage/lib/vocabulary";

interface QuantitySelectProps {
  readonly vocabulary: ChannelVocabulary;
  readonly role: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
}

/**
 * Quantities the chosen role allows. The empty choice exists only for roles
 * the vocabulary lists in `roles_without_quantity`.
 */
export function QuantitySelect({ vocabulary, role, value, onChange }: QuantitySelectProps) {
  return (
    <FieldSelect
      label="Quantity"
      testId="edit-quantity"
      value={value}
      options={quantityOptions(vocabulary, role)}
      onChange={onChange}
    />
  );
}
