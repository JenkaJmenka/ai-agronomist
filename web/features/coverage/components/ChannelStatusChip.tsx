import { Chip } from "@/components/ui/Chip";
import type { Severity } from "@/lib/severity";

/** Channel statuses of `site_channels` (migration 036) mapped onto the §7.2 chip colours. */
const STATUS_SEVERITY: Readonly<Record<string, Severity>> = {
  measured: "normal",
  derived: "normal",
  imputed: "normal",
  calibrating: "unclassified",
  unclassified: "unclassified",
  placeholder: "warning",
  flatlined: "warning",
  sparse: "warning",
  duplicate: "warning",
  suspect: "warning",
  absent: "critical",
};

export function ChannelStatusChip({ status }: { readonly status: string }) {
  return (
    <span data-testid="channel-status" data-status={status}>
      <Chip severity={STATUS_SEVERITY[status] ?? "unclassified"}>{status}</Chip>
    </span>
  );
}
