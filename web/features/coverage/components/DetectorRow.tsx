import type { SiteDetector } from "@/features/coverage/api/coverage";

const CELL = "py-2 pr-4 align-top text-sm";

export function DetectorRow({ detector }: { readonly detector: SiteDetector }) {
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
      <td className={CELL} data-testid="detector-alerting">
        {detector.alerting_enabled ? "Alerting on" : "Alerting off"}
      </td>
    </tr>
  );
}
