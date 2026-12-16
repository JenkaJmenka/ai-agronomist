/** Pure helpers over the channel vocabulary payload (ADR-041 §3.1). */

import type { ChannelVocabulary, SiteChannel } from "@/features/coverage/api/coverage";

/** Select value for "unit unknown"; sent to the API as null. */
export const UNKNOWN_UNIT = "unknown";

export interface SelectOption {
  readonly value: string;
  readonly label: string;
  /** A placeholder that shows but cannot be chosen. */
  readonly disabled?: boolean;
}

/** Channel keys come from vendor headers: show underscores as spaces. */
export function displayKey(key: string): string {
  return key.replaceAll("_", " ");
}

/** True when the role may be declared without a quantity. */
export function roleAllowsNoQuantity(vocab: ChannelVocabulary, role: string): boolean {
  return vocab.roles_without_quantity.includes(role);
}

/**
 * Quantity choices for a role: only quantities the vocabulary allows for it,
 * plus an empty choice ("" = none) when the role may have no quantity.
 */
export function quantityOptions(vocab: ChannelVocabulary, role: string): SelectOption[] {
  const allowed = vocab.quantities
    .filter((q) => q.roles.includes(role))
    .map((q) => ({ value: q.quantity, label: displayKey(q.quantity) }));
  return roleAllowsNoQuantity(vocab, role) ? [{ value: "", label: "None" }, ...allowed] : allowed;
}

/** Unit choices for a quantity: its units plus "unknown". */
export function unitOptions(vocab: ChannelVocabulary, quantity: string): SelectOption[] {
  const entry = vocab.quantities.find((q) => q.quantity === quantity);
  const units = quantity && entry ? entry.units : [];
  return [...units.map((u) => ({ value: u, label: u })), { value: UNKNOWN_UNIT, label: "unknown" }];
}

/** Empty location is allowed (unknown); otherwise it must fully match the pattern. */
export function isLocationValid(pattern: string, location: string): boolean {
  if (location === "") return true;
  try {
    return new RegExp(`^(?:${pattern})$`).test(location);
  } catch {
    // An unparseable pattern is left to the server, which validates anyway.
    return true;
  }
}

/** Unclassified channels first, then by key (stable for equal keys). */
export function sortChannels(channels: readonly SiteChannel[]): SiteChannel[] {
  return [...channels].sort((a, b) => {
    const ua = a.role === "unclassified" ? 0 : 1;
    const ub = b.role === "unclassified" ? 0 : 1;
    if (ua !== ub) return ua - ub;
    return a.channel_key.localeCompare(b.channel_key);
  });
}

/** The location value of channels that come from the weather station. */
export const METEO_LOCATION = "meteo";

/**
 * Whether the channels table shows the Location column (review PR-328 M6).
 * Shown when any channel comes from the weather station (`meteo`), so an
 * operator can tell outdoor light or temperature from the greenhouse's own
 * sensors, or when channels sit in two or more places. Hidden when no
 * channel has a location, or when every located channel shares one
 * non-meteo location: then the column says nothing a row does not.
 */
export function showLocationColumn(channels: readonly SiteChannel[]): boolean {
  const locations = new Set<string>();
  for (const c of channels) {
    if (c.location == null || c.location === "") continue;
    if (c.location === METEO_LOCATION) return true;
    locations.add(c.location);
    if (locations.size > 1) return true;
  }
  return false;
}
