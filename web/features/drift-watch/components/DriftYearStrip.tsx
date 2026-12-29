"use client";

import { type KeyboardEvent, type PointerEvent as ReactPointerEvent, useMemo, useRef } from "react";

import {
  type ChartWindow,
  DAY_MS,
  MIN_WINDOW_MS,
  moveWindow,
  resizeWindow,
  windowFractions,
} from "@/features/drift-watch/lib/driftChartWindow";
import { PLOT_LEFT_PX, PLOT_RIGHT_PX } from "@/features/drift-watch/lib/plotGeometry";
import { type SparklinePoint, sparklinePath } from "@/features/drift-watch/lib/sparkline";

/** SVG user units; the SVG stretches to the strip's width. */
const VIEW_W = 1000;
const VIEW_H = 48;
const MARK_H = 4;
const BOX_STEP_MS = 7 * DAY_MS;

type DragKind = "move" | "from" | "to";

interface DragState {
  readonly kind: DragKind;
  readonly startX: number;
  readonly startWin: ChartWindow;
  readonly widthPx: number;
  last: ChartWindow | null;
}

export interface YearStripMark {
  readonly key: string;
  /** Fractions 0..1 of the year. */
  readonly left: number;
  readonly width: number;
}

interface DriftYearStripProps {
  readonly year: ChartWindow;
  readonly window: ChartWindow;
  /** Daily means of the deviation over the year. */
  readonly points: readonly SparklinePoint[];
  /** Stored episode spans as fractions of the year. */
  readonly marks: readonly YearStripMark[];
  /**
   * Called on every pointer move while dragging; the URL is not written. Called with null when
   * the drag is cancelled: the preview is dropped and the view goes back to the URL's window.
   */
  readonly onPreview: (win: ChartWindow | null) => void;
  /** Called once on release and on each key press: the window to keep. */
  readonly onCommit: (win: ChartWindow) => void;
}

const utcDate = (ms: number): string => new Date(ms).toISOString().slice(0, 10);

const pct = (fraction: number): string => `${fraction * 100}%`;

function windowAfter(kind: DragKind, win: ChartWindow, deltaMs: number, year: ChartWindow) {
  return kind === "move" ? moveWindow(win, deltaMs, year) : resizeWindow(win, kind, deltaMs, year);
}

/**
 * Full-year strip of the drift chart page (ADR-117 D4): the daily mean deviation, the stored
 * episodes as marks and the visible window as a box with two handles. Dragging previews; the
 * release and each key press commit.
 */
export function DriftYearStrip({
  year,
  window: win,
  points,
  marks,
  onPreview,
  onCommit,
}: DriftYearStripProps) {
  const plotRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<DragState | null>(null);

  const path = useMemo(
    () =>
      sparklinePath(points, { startMs: year.fromMs, endMs: year.toMs }, VIEW_W, VIEW_H - MARK_H),
    [points, year.fromMs, year.toMs],
  );
  const box = windowFractions(win, year);
  const least = Math.min(MIN_WINDOW_MS, year.toMs - year.fromMs);

  const startDrag = (kind: DragKind) => (event: ReactPointerEvent<HTMLDivElement>) => {
    const widthPx = plotRef.current?.getBoundingClientRect().width ?? 0;
    if (!(widthPx > 0)) return;
    event.preventDefault();
    const target = event.currentTarget;
    if (typeof target.setPointerCapture === "function") target.setPointerCapture(event.pointerId);
    dragRef.current = { kind, startX: event.clientX, startWin: win, widthPx, last: null };
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    const deltaMs = ((event.clientX - drag.startX) / drag.widthPx) * (year.toMs - year.fromMs);
    const next = windowAfter(drag.kind, drag.startWin, deltaMs, year);
    drag.last = next;
    onPreview(next);
  };

  const onPointerUp = () => {
    const drag = dragRef.current;
    dragRef.current = null;
    if (drag?.last) onCommit(drag.last);
  };

  // Also the lost-capture handler: after a release the drag is already closed, so it does nothing.
  const onPointerCancel = () => {
    const drag = dragRef.current;
    dragRef.current = null;
    // An interrupted drag keeps nothing: drop the preview, the URL's window shows again.
    if (drag?.last) onPreview(null);
  };

  const onKey = (kind: DragKind) => (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const sign = event.key === "ArrowRight" ? 1 : -1;
    const step = kind === "move" ? BOX_STEP_MS : event.shiftKey ? 7 * DAY_MS : DAY_MS;
    onCommit(windowAfter(kind, win, sign * step, year));
  };

  const handles = [
    {
      kind: "from" as const,
      label: "Window start",
      at: box.left,
      now: win.fromMs,
      min: year.fromMs,
      max: win.toMs - least,
    },
    {
      kind: "to" as const,
      label: "Window end",
      at: box.left + box.width,
      now: win.toMs,
      min: win.fromMs + least,
      max: year.toMs,
    },
  ];

  return (
    <div data-testid="year-strip" className="flex flex-col gap-1">
      <div className="text-xs text-text-muted" style={{ paddingLeft: PLOT_LEFT_PX }}>
        Full year
      </div>
      {/* The plot starts and ends where the K charts' plot areas do (e2e/drift-chart.spec.ts). */}
      <div style={{ paddingLeft: PLOT_LEFT_PX, paddingRight: PLOT_RIGHT_PX }}>
        <div
          ref={plotRef}
          data-testid="year-plot"
          className="relative h-12 touch-none select-none"
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel}
          onLostPointerCapture={onPointerCancel}
        >
          <svg
            aria-hidden="true"
            className="absolute inset-0 block h-full w-full"
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            preserveAspectRatio="none"
          >
            {path ? (
              <path
                data-testid="year-line"
                d={path}
                fill="none"
                strokeWidth={1.5}
                vectorEffect="non-scaling-stroke"
                style={{ stroke: "var(--chart-1)" }}
              />
            ) : null}
            {marks.map((mark) => (
              <rect
                key={mark.key}
                data-testid="year-mark"
                x={mark.left * VIEW_W}
                y={VIEW_H - MARK_H}
                width={Math.max(2, mark.width * VIEW_W)}
                height={MARK_H}
                style={{ fill: "var(--sev-warning)" }}
              />
            ))}
          </svg>
          {/* The box sets one value, the window's position in the year; its span stays fixed. */}
          <div
            data-testid="year-window"
            role="slider"
            aria-label="Window position"
            aria-valuemin={year.fromMs}
            aria-valuemax={year.toMs - (win.toMs - win.fromMs)}
            aria-valuenow={win.fromMs}
            aria-valuetext={`${utcDate(win.fromMs)} to ${utcDate(win.toMs)}`}
            tabIndex={0}
            className="absolute inset-y-0 cursor-grab rounded-sm"
            style={{
              left: pct(box.left),
              width: pct(box.width),
              backgroundColor: "color-mix(in srgb, var(--accent) 16%, transparent)",
              border: "1px solid var(--accent)",
            }}
            onPointerDown={startDrag("move")}
            onKeyDown={onKey("move")}
          />
          {handles.map((handle) => (
            <div
              key={handle.kind}
              data-testid={`year-handle-${handle.kind}`}
              role="slider"
              aria-label={handle.label}
              aria-valuemin={handle.min}
              aria-valuemax={handle.max}
              aria-valuenow={handle.now}
              aria-valuetext={utcDate(handle.now)}
              tabIndex={0}
              className="absolute inset-y-0 w-2 -translate-x-1/2 cursor-ew-resize rounded-sm"
              style={{ left: pct(handle.at), backgroundColor: "var(--accent)" }}
              onPointerDown={startDrag(handle.kind)}
              onKeyDown={onKey(handle.kind)}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
