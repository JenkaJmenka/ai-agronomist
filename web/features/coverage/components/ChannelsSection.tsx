import { Card } from "@/components/ui/Card";
import type { SiteChannel } from "@/features/coverage/api/coverage";
import { ChannelRow } from "@/features/coverage/components/ChannelRow";
import { SectionState } from "@/features/coverage/components/SectionState";
import { showLocationColumn, sortChannels } from "@/features/coverage/lib/vocabulary";

export const CHANNELS_EMPTY_TEXT =
  "No channels known for this greenhouse yet. Upload data or connect a live source.";

interface ChannelsSectionProps {
  readonly channels: readonly SiteChannel[] | undefined;
  readonly isLoading: boolean;
  readonly error: Error | null;
  readonly openKey: string | null;
  readonly onOpen: (key: string) => void;
}

const HEADERS = ["Channel", "Role", "Quantity", "Unit", "Location", "Status", "Last seen"];

/**
 * Every channel of the greenhouse, unclassified ones first. The Location
 * column shows when any channel is on the weather station (meteo) or the
 * channels sit in two or more places (`showLocationColumn`); it stays
 * editable in the edit panel either way.
 */
export function ChannelsSection({
  channels,
  isLoading,
  error,
  openKey,
  onOpen,
}: ChannelsSectionProps) {
  const rows = sortChannels(channels ?? []);
  const showLocation = showLocationColumn(rows);
  const headers = showLocation ? HEADERS : HEADERS.filter((h) => h !== "Location");
  return (
    <Card title="Channels">
      <SectionState
        isLoading={isLoading}
        error={error}
        what="channels"
        isEmpty={rows.length === 0}
        emptyText={CHANNELS_EMPTY_TEXT}
        testId="channels"
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left" data-testid="channels-table">
            <thead>
              <tr className="border-b border-border">
                {headers.map((h) => (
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
              {rows.map((channel) => (
                <ChannelRow
                  key={channel.channel_key}
                  channel={channel}
                  isOpen={channel.channel_key === openKey}
                  onOpen={onOpen}
                  showLocation={showLocation}
                />
              ))}
            </tbody>
          </table>
        </div>
      </SectionState>
    </Card>
  );
}
