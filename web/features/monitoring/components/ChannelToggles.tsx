"use client";

import { getChannelLabel } from "@/features/monitoring/lib/channelMeta";
import { channelColorVar } from "@/lib/colors";

interface ChannelTogglesProps {
  readonly channels: string[];
  readonly visible: ReadonlySet<string>;
  readonly onToggle: (channel: string) => void;
}

/** Pure client-side visibility toggles — the chart re-renders locally,
 *  never refetching (fixes the 35-45 s Streamlit channel-toggle cost). */
export function ChannelToggles({ channels, visible, onToggle }: ChannelTogglesProps) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-2" data-testid="channel-toggles">
      {channels.map((ch, i) => (
        <label key={ch} className="flex cursor-pointer items-center gap-1.5 text-sm">
          <input
            type="checkbox"
            checked={visible.has(ch)}
            data-channel={ch}
            onChange={() => onToggle(ch)}
            className="accent-current"
            style={{ color: channelColorVar(i) }}
          />
          <span
            className="inline-block h-2 w-2 rounded-full"
            style={{ background: channelColorVar(i) }}
            aria-hidden="true"
          />
          <span title={ch}>{getChannelLabel(ch)}</span>
        </label>
      ))}
    </div>
  );
}
