import { cleanup, render, screen } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MonitoringJumpLink } from "@/features/anomalies/components/MonitoringJumpLink";
import { monitoringJumpWindow } from "@/features/anomalies/lib/anomalyJumpWindow";

// Data-fetching plumbing (it only clamps the window to the data horizon).
vi.mock("@/features/monitoring/hooks/useReadingsBounds", () => ({
  useReadingsBounds: () => ({ minTimestamp: null, maxTimestamp: null }),
}));

// The current page URL: shared dashboard keys the link must copy as today.
const PAGE_URL = "tenant=t_probe&gh=gh_probe&threshold=0.42&refresh=30&saved=view_1";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(PAGE_URL),
}));

afterEach(cleanup);

const START = "2026-06-02T00:00:00Z";
const END = "2026-06-02T04:00:00+00:00";
const CHANNELS = ["probe_a", "probe_b"];

function Wrapper({ children }: { readonly children: ReactNode }) {
  return <NuqsTestingAdapter searchParams={`?${PAGE_URL}`}>{children}</NuqsTestingAdapter>;
}

function renderLink(episode: { start_ts: string; end_ts: string; record_id?: string | null }) {
  render(<MonitoringJumpLink timestamp={START} channels={CHANNELS} episode={episode} />, {
    wrapper: Wrapper,
  });
  const href = screen.getByRole("link").getAttribute("href") ?? "";
  cleanup();
  expect(href.startsWith("/monitoring?")).toBe(true);
  return new URL(href, "http://localhost").searchParams;
}

describe("MonitoringJumpLink", () => {
  it("writes episodeId, episodeFrom and episodeTo when the episode has a record id", () => {
    const params = renderLink({ start_ts: START, end_ts: END, record_id: "rec-9" });
    expect(params.get("episodeId")).toBe("rec-9");
    expect(params.get("episodeFrom")).toBe("2026-06-02T00:00:00.000Z");
    expect(params.get("episodeTo")).toBe("2026-06-02T04:00:00.000Z");
  });

  it("writes none of the three keys without a record id", () => {
    for (const recordId of [undefined, null, ""]) {
      const params = renderLink({ start_ts: START, end_ts: END, record_id: recordId });
      expect(params.has("episodeId"), String(recordId)).toBe(false);
      expect(params.has("episodeFrom"), String(recordId)).toBe(false);
      expect(params.has("episodeTo"), String(recordId)).toBe(false);
    }
    // A record id with an unparseable span writes none of them either.
    const broken = renderLink({ start_ts: START, end_ts: "not-a-date", record_id: "rec-9" });
    expect(broken.has("episodeId")).toBe(false);
    expect(broken.has("episodeFrom")).toBe(false);
    expect(broken.has("episodeTo")).toBe(false);
    // Control: the same render path does write them when the id is there.
    expect(renderLink({ start_ts: START, end_ts: END, record_id: "rec-9" }).has("episodeId")).toBe(
      true,
    );
  });

  it("keeps from, to, channel, threshold and live as before", () => {
    const window = monitoringJumpWindow(
      { timestamp: START, episode: { start_ts: START, end_ts: END } },
      { datasetEnd: null },
    );
    if (window === null) throw new Error("expected a jump window");

    const withId = renderLink({ start_ts: START, end_ts: END, record_id: "rec-9" });
    const withoutId = renderLink({ start_ts: START, end_ts: END });
    for (const params of [withId, withoutId]) {
      expect(params.get("from")).toBe(window.from.toISOString());
      expect(params.get("to")).toBe(window.to.toISOString());
      expect(params.get("channel")).toBe("probe_a,probe_b");
      expect(params.get("threshold")).toBe("0.42");
      expect(params.get("live")).toBe("false");
      expect(params.get("tenant")).toBe("t_probe");
      expect(params.get("gh")).toBe("gh_probe");
      expect(params.get("refresh")).toBe("30");
      expect(params.get("saved")).toBe("view_1");
    }
    // Apart from the three episode keys the two links are identical.
    for (const key of ["episodeId", "episodeFrom", "episodeTo"]) withId.delete(key);
    expect(withId.toString()).toBe(withoutId.toString());
  });
});
