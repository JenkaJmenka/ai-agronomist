import { Card } from "@/components/ui/Card";
import type { SiteDetector } from "@/features/coverage/api/coverage";
import { DetectorRow } from "@/features/coverage/components/DetectorRow";
import { SectionState } from "@/features/coverage/components/SectionState";
import { DETECTOR_MUTE_HELP_TEXT } from "@/features/coverage/lib/alerting";

export const DETECTORS_EMPTY_TEXT =
  "No detectors known for this greenhouse yet. Upload data or connect a live source.";

export const FAULTS_NOT_WATCHED_TEXT =
  "Faults not watched: not available yet (needs the coverage API of ADR-016 P2).";

interface DetectorsSectionProps {
  readonly tenant: string;
  readonly gh: string;
  readonly detectors: readonly SiteDetector[] | undefined;
  readonly isLoading: boolean;
  readonly error: Error | null;
}

const HEADERS = ["Detector", "State", "Reason", "Alerting"];

/** Per-site detector states; the unwatched-faults list needs an API that does not exist yet. */
export function DetectorsSection({
  tenant,
  gh,
  detectors,
  isLoading,
  error,
}: DetectorsSectionProps) {
  const rows = detectors ?? [];
  return (
    <Card title="Detectors">
      <SectionState
        isLoading={isLoading}
        error={error}
        what="detectors"
        isEmpty={rows.length === 0}
        emptyText={DETECTORS_EMPTY_TEXT}
        testId="detectors"
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left" data-testid="detectors-table">
            <thead>
              <tr className="border-b border-border">
                {HEADERS.map((h) => (
                  <th
                    key={h}
                    className="pb-2 pr-4 text-xs font-semibold uppercase tracking-wide text-text-muted"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <DetectorRow
                  key={`${d.detector_id}|${d.binding_key}`}
                  detector={d}
                  tenant={tenant}
                  gh={gh}
                />
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-sm text-text-muted" data-testid="detector-mute-help">
          {DETECTOR_MUTE_HELP_TEXT}
        </p>
      </SectionState>
      <p className="mt-3 text-sm text-text-muted" data-testid="faults-not-watched">
        {FAULTS_NOT_WATCHED_TEXT}
      </p>
    </Card>
  );
}
