import { Chip } from "@/components/ui/Chip";
import type { Severity } from "@/lib/severity";

/** The model gives a word, never a number (ADR-041 §5.4 rule 7); it is shown as that word. */
const LEVEL_SEVERITY: ReadonlyMap<string, Severity> = new Map<string, Severity>([
  ["low", "unclassified"],
  ["medium", "warning"],
  ["high", "normal"],
]);

export function ConfidenceChip({ level }: { readonly level: string }) {
  const severity = LEVEL_SEVERITY.get(level);
  const known = severity !== undefined;
  return (
    <span data-testid="proposal-confidence" data-level={known ? level : "unknown"}>
      <Chip severity={severity ?? "unclassified"}>
        {known ? `${level} confidence` : "confidence not given"}
      </Chip>
    </span>
  );
}
