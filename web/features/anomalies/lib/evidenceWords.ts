/** Turns the stored evidence pack into one plain-words line per `evN` reference (ADR-018 §4.1). */

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function humanize(key: string): string {
  return key.replace(/_/g, " ");
}

function scalarText(value: unknown): string | null {
  if (typeof value === "string" || typeof value === "boolean") return String(value);
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  if (Array.isArray(value) && value.every((v) => typeof v === "string")) return value.join(", ");
  return null;
}

function describe(item: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const [key, value] of Object.entries(item)) {
    if (key === "ref") continue;
    const text = scalarText(value);
    if (text !== null && text !== "") {
      parts.push(`${humanize(key)} ${text}`);
    } else if (isRecord(value)) {
      // Nested window statistics (baseline / episode): one short clause each.
      const inner = describe(value);
      if (inner) parts.push(`${humanize(key)} (${inner})`);
    }
  }
  return parts.join(", ");
}

/** Walks the pack; every object carrying a string `ref` becomes one entry. */
export function evidenceWords(evidence: unknown): ReadonlyMap<string, string> {
  const out = new Map<string, string>();
  const walk = (node: unknown): void => {
    if (Array.isArray(node)) {
      for (const child of node) walk(child);
    } else if (isRecord(node)) {
      if (typeof node.ref === "string") out.set(node.ref, describe(node));
      for (const value of Object.values(node)) walk(value);
    }
  };
  walk(evidence);
  return out;
}
