import type { SiteDetector } from "@/features/coverage/api/coverage";
import { DetectorAlertingCell } from "@/features/coverage/components/DetectorAlertingCell";

const CELL = "py-2 pr-4 align-top text-sm";

interface DetectorRowProps {
  readonly detector: SiteDetector;
  readonly tenant: string;
  readonly gh: string;
}

export function DetectorRow({ detector, tenant, gh }: DetectorRowProps) {
  return (
    <tr
      data-testid={`detector-row-${detector.detector_id}-${detector.binding_key}`}
      className="border-b border-border"
    >
      <td className={`${CELL} font-medium`}>
        {detector.detector_id}
        {detector.binding_key ? (
          <span className="block text-xs text-text-muted">{detector.binding_key}</span>
        ) : null}
      </td>
      <td className={CELL} data-testid="detector-state">
        {detector.state}
      </td>
      <td className={`${CELL} text-text-muted`}>{detector.state_reason ?? "—"}</td>
      <td className={CELL}>
        <DetectorAlertingCell detector={detector} tenant={tenant} gh={gh} />
      </td>
    </tr>
  );
}
