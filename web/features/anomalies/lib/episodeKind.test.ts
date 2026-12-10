import { describe, expect, it } from "vitest";

import type { AnomalyEpisode } from "@/features/anomalies/api/episodes";
import { hasNoSamples, isDetectorRecordEpisode } from "@/features/anomalies/lib/episodeKind";

// Exactly what _site_detector_episode_dict (anomaly_episode_service.py) sends.
const SITE_EPISODE: AnomalyEpisode = {
  episode_id: "rec-site-1",
  record_id: "rec-site-1",
  channel: "air_temperature",
  detector: "pair_air_canopy",
  direction: null,
  start_ts: "2026-01-01T00:00:00Z",
  end_ts: "2026-01-01T06:00:00Z",
  duration_seconds: 21600,
  sample_count: 0,
  peak_score: 0,
  peak_ts: "2026-01-01T00:00:00Z",
  severity: "unclassified",
  first_value: null,
  last_value: null,
  peak_value: null,
  trend: "flat",
  movement: "steady",
  slope_per_hour: null,
  affected_sensors: ["air_temperature", "canopy_temperature"],
  headline: "Sensor check (pair air canopy): air temperature",
  is_truncated_start: false,
  is_truncated_end: false,
  samples: [],
  // Not sent by the backend for this row; the schema parses them to null.
  frozen_sample_count: null,
  raw_slot_count: null,
};

const SAMPLE: AnomalyEpisode["samples"][number] = {
  timestamp: "2026-01-01T00:00:00Z",
  anomaly_score: 1,
  affected_sensors: [],
  values: {},
};

describe("episodeKind", () => {
  it("hasNoSamples is true only when sample_count is 0 and samples is empty", () => {
    expect(hasNoSamples(SITE_EPISODE)).toBe(true);
    // stuck_fault: one alert per freeze, sample_count 1 (samples may be empty).
    expect(hasNoSamples({ sample_count: 1, samples: [] })).toBe(false);
    expect(hasNoSamples({ sample_count: 1, samples: [SAMPLE] })).toBe(false);
    expect(hasNoSamples({ sample_count: 10, samples: [] })).toBe(false);
    expect(hasNoSamples({ sample_count: 10, samples: [SAMPLE] })).toBe(false);
  });

  it("isDetectorRecordEpisode is false for a drift_watch episode and true for a site-detector episode", () => {
    expect(isDetectorRecordEpisode(SITE_EPISODE)).toBe(true);
    expect(isDetectorRecordEpisode({ ...SITE_EPISODE, detector: "drift_watch" })).toBe(false);
    expect(isDetectorRecordEpisode({ ...SITE_EPISODE, detector: "stuck_tolerant" })).toBe(true);
    expect(
      isDetectorRecordEpisode({ ...SITE_EPISODE, detector: "stuck_fault", sample_count: 1 }),
    ).toBe(false);
  });
});
