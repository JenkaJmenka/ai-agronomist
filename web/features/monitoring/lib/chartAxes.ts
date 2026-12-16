/**
 * Y-axis layout for the sensor time-series chart.
 *
 * Axes follow the unit of the *visible* channels, never the value range, so a
 * channel that crosses 1.0 never jumps to another axis. At most two axes:
 * first unit left, second unit right. With three or more units the chart can
 * normalize every series to 0–100 % of its own range on one shared axis.
 */
import { CHANNEL_META } from "@/features/monitoring/lib/channelMeta";

export type AxisMode = "single" | "dual" | "normalized";

export interface AxisSpec {
  /** uPlot scale key. */
  readonly scale: string;
  readonly side: "left" | "right";
  readonly label: string;
  /** Index in `channels` when exactly one visible channel uses the axis. */
  readonly soleChannelIndex: number | null;
}

export interface AxisLayout {
  readonly mode: AxisMode;
  /** True when 3+ units are visible, so the normalize toggle applies. */
  readonly overflow: boolean;
  /** uPlot scale key per channel (same order as `channels`). */
  readonly scaleByChannel: readonly string[];
  readonly axes: readonly AxisSpec[];
}

export const NORMALIZED_SCALE = "norm";

export function channelUnit(channel: string): string {
  return CHANNEL_META[channel]?.unit ?? "";
}

function scaleKey(unitIndex: number): string {
  return `u${unitIndex}`;
}

export function computeAxisLayout(
  channels: readonly string[],
  visible: ReadonlySet<string>,
  normalize: boolean,
): AxisLayout {
  const visibleIdx = channels.flatMap((ch, i) => (visible.has(ch) ? [i] : []));
  const units: string[] = [];
  for (const i of visibleIdx) {
    const unit = channelUnit(channels[i]);
    if (!units.includes(unit)) units.push(unit);
  }
  const overflow = units.length > 2;

  if (overflow && normalize) {
    return {
      mode: "normalized",
      overflow,
      scaleByChannel: channels.map(() => NORMALIZED_SCALE),
      axes: [
        {
          scale: NORMALIZED_SCALE,
          side: "left",
          label: "% of each series range",
          soleChannelIndex: null,
        },
      ],
    };
  }

  // Units 3+ (overflow, normalize off) share the left axis: raw old behaviour.
  const unitSlot = (unit: string): number => {
    const slot = units.indexOf(unit);
    return slot === 1 ? 1 : 0;
  };
  const scaleByChannel = channels.map((ch) => scaleKey(unitSlot(channelUnit(ch))));
  const axes: AxisSpec[] = units.slice(0, 2).map((unit, slot) => {
    const users = visibleIdx.filter((i) => scaleByChannel[i] === scaleKey(slot));
    return {
      scale: scaleKey(slot),
      side: slot === 0 ? "left" : "right",
      label: unit,
      soleChannelIndex: users.length === 1 ? users[0] : null,
    };
  });
  if (axes.length === 0) {
    axes.push({ scale: scaleKey(0), side: "left", label: "", soleChannelIndex: null });
  }
  return { mode: axes.length === 2 ? "dual" : "single", overflow, scaleByChannel, axes };
}

/** Min–max scale to 0..100 over finite values; flat series sit at 50. */
export function normalizeSeries(values: readonly (number | null)[]): (number | null)[] {
  let min = Number.POSITIVE_INFINITY;
  let max = Number.NEGATIVE_INFINITY;
  for (const v of values) {
    if (v === null) continue;
    if (v < min) min = v;
    if (v > max) max = v;
  }
  const span = max - min;
  return values.map((v) => {
    if (v === null) return null;
    return span > 0 ? ((v - min) / span) * 100 : 50;
  });
}
