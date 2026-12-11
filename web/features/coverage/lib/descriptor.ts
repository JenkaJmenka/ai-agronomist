/** Edit-form state for one channel descriptor, kept valid against the vocabulary. */

import type { ChannelVocabulary, SiteChannel } from "@/features/coverage/api/coverage";
import { quantityOptions, UNKNOWN_UNIT, unitOptions } from "@/features/coverage/lib/vocabulary";

export interface Descriptor {
  readonly role: string;
  /** "" = no quantity (valid only for `roles_without_quantity`, else "not chosen yet"). */
  readonly quantity: string;
  /** `UNKNOWN_UNIT` = sent as null. */
  readonly unit: string;
  readonly location: string;
}

/** Keeps the unit only when the quantity offers it; otherwise "unknown". */
export function applyQuantity(
  vocab: ChannelVocabulary,
  state: Descriptor,
  quantity: string,
): Descriptor {
  const units = unitOptions(vocab, quantity);
  const unit = units.some((o) => o.value === state.unit) ? state.unit : UNKNOWN_UNIT;
  return { ...state, quantity, unit };
}

/**
 * Keeps the quantity only when the new role allows it, otherwise takes the
 * role's first option (and cascades to the unit). Unclassified has no location.
 */
export function applyRole(vocab: ChannelVocabulary, state: Descriptor, role: string): Descriptor {
  const options = quantityOptions(vocab, role);
  const keep = options.some((o) => o.value === state.quantity);
  const next = applyQuantity(
    vocab,
    { ...state, role },
    keep ? state.quantity : (options[0]?.value ?? ""),
  );
  return role === "unclassified" ? { ...next, location: "" } : next;
}

/**
 * Seeds the form from a stored row. A stored quantity the role does not offer
 * becomes "" (the form then asks for one), and a stored unit the quantity does
 * not offer becomes "unknown", so every select shows what the state holds.
 */
export function initialDescriptor(vocab: ChannelVocabulary, channel: SiteChannel): Descriptor {
  const role = channel.role;
  const stored = channel.quantity ?? "";
  const quantity = quantityOptions(vocab, role).some((o) => o.value === stored) ? stored : "";
  const storedUnit = channel.unit ?? UNKNOWN_UNIT;
  const unit = unitOptions(vocab, quantity).some((o) => o.value === storedUnit)
    ? storedUnit
    : UNKNOWN_UNIT;
  const location = role === "unclassified" ? "" : (channel.location ?? "");
  return { role, quantity, unit, location };
}
