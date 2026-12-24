import uPlot from "uplot";

import { chartTokens } from "@/components/charts/chartTheme";

/**
 * Paints an episode span over the full plot height: a translucent fill plus a
 * 1 px line at each edge, so it reads apart from the red score bands. Clipped
 * to the plot box. Colours are read per draw so a theme flip repaints them.
 */
export function drawEpisodeBand(u: uPlot, band: readonly [number, number]): void {
  const { ctx, bbox } = u;
  const plotLeft = bbox.left;
  const plotRight = bbox.left + bbox.width;
  const startPos = u.valToPos(band[0], "x", true);
  const endPos = u.valToPos(band[1], "x", true);
  const left = Math.max(startPos, plotLeft);
  const right = Math.min(endPos, plotRight);
  if (right <= left) return;

  const tokens = chartTokens();
  // Canvas coordinates are device pixels; 1 CSS px is pxRatio of them.
  const lineWidth = uPlot.pxRatio > 0 ? uPlot.pxRatio : 1;
  ctx.save();
  ctx.fillStyle = tokens.episodeBand;
  ctx.fillRect(left, bbox.top, right - left, bbox.height);
  ctx.strokeStyle = tokens.episodeBandEdge;
  ctx.lineWidth = lineWidth;
  ctx.beginPath();
  // An edge outside the plot box is not drawn: the span continues off-chart.
  if (startPos >= plotLeft) {
    ctx.moveTo(left + lineWidth / 2, bbox.top);
    ctx.lineTo(left + lineWidth / 2, bbox.top + bbox.height);
  }
  if (endPos <= plotRight) {
    ctx.moveTo(right - lineWidth / 2, bbox.top);
    ctx.lineTo(right - lineWidth / 2, bbox.top + bbox.height);
  }
  ctx.stroke();
  ctx.restore();
}
