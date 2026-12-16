import type { SiteChannel } from "@/features/coverage/api/coverage";
import { ChannelStatusChip } from "@/features/coverage/components/ChannelStatusChip";
import { OperatorBadge } from "@/features/coverage/components/OperatorBadge";
import { displayKey } from "@/features/coverage/lib/vocabulary";
import { formatTimestamp } from "@/lib/formatTime";

interface ChannelRowProps {
  readonly channel: SiteChannel;
  readonly isOpen: boolean;
  readonly onOpen: (key: string) => void;
  /** False when no channel is on meteo and at most one location is used (`showLocationColumn`). */
  readonly showLocation?: boolean;
}

const CELL = "py-2 pr-4 align-top text-sm";

/** One channel; the key button opens its edit sheet. */
export function ChannelRow({ channel, isOpen, onOpen, showLocation = true }: ChannelRowProps) {
  const unclassified = channel.role === "unclassified";
  return (
    <tr
      data-testid={`channel-row-${channel.channel_key}`}
      data-role={channel.role}
      className={`border-b border-border ${isOpen ? "bg-accent-soft" : ""}`}
    >
      <td className={CELL}>
        <button
          type="button"
          data-testid={`channel-edit-${channel.channel_key}`}
          onClick={() => onOpen(channel.channel_key)}
          aria-label={`Edit ${displayKey(channel.channel_key)}`}
          className="text-left font-medium text-accent underline-offset-2 hover:underline"
        >
          {displayKey(channel.channel_key)}
        </button>
        {unclassified ? (
          <p className="text-xs text-sev-warning" data-testid="channel-unwatched">
            Not watched until it has a role
          </p>
        ) : null}
      </td>
      <td className={CELL}>
        <div className="flex flex-wrap items-center gap-1">
          <span>{displayKey(channel.role)}</span>
          {channel.declared_by === "operator" ? <OperatorBadge /> : null}
        </div>
      </td>
      <td className={CELL}>{channel.quantity ? displayKey(channel.quantity) : "—"}</td>
      <td className={CELL}>{channel.unit ?? "—"}</td>
      {showLocation ? (
        <td className={CELL} data-testid="channel-location">
          {channel.location ?? "—"}
        </td>
      ) : null}
      <td className={CELL}>
        <ChannelStatusChip status={channel.status} />
      </td>
      <td className={`${CELL} whitespace-nowrap text-text-muted`}>
        {formatTimestamp(channel.last_seen)}
      </td>
    </tr>
  );
}
