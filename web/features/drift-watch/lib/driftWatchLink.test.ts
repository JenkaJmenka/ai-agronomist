import { describe, expect, it } from "vitest";

import {
  buildDriftWatchHref,
  matchesLinkedEpisode,
} from "@/features/drift-watch/lib/driftWatchLink";

describe("buildDriftWatchHref", () => {
  it("encodes scope and episode params, carries dashboard keys, and matches its own output", () => {
    const carry = new URLSearchParams("tenant=old&gh=gh_old&from=2026-01-01&threshold=0.4&junk=1");
    const href = buildDriftWatchHref(
      {
        tenant: "tenant_1",
        gh: "gh_B",
        inputId: "temp_paired",
        episode: "2026-06-01T12:00:00+00:00",
        direction: "+",
      },
      carry,
    );
    const [path, query] = href.split("?");
    expect(path).toBe("/drift-watch");
    // "+" must be percent-encoded, or it reads back as a space.
    expect(query).toContain("episode=2026-06-01T12%3A00%3A00%2B00%3A00");
    expect(query).toContain("direction=%2B");
    const q = new URLSearchParams(query);
    expect(Object.fromEntries(q)).toEqual({
      tenant: "tenant_1",
      gh: "gh_B",
      from: "2026-01-01",
      threshold: "0.4",
      input_id: "temp_paired",
      episode: "2026-06-01T12:00:00+00:00",
      direction: "+",
    });

    // Without an episode the link is scope-only (nav-style).
    expect(buildDriftWatchHref({ tenant: "t", gh: "g", episode: null })).toBe(
      "/drift-watch?tenant=t&gh=g",
    );

    // The page matches the link back to the episode, Z vs +00:00 included;
    // direction is optional (an alert card does not know it).
    const ep = {
      input_id: "temp_paired",
      direction: "+",
      first_detected_ts: "2026-06-01T12:00:00Z",
    };
    const ref = { inputId: q.get("input_id"), episode: q.get("episode") ?? "", direction: null };
    expect(matchesLinkedEpisode(ep, ref)).toBe(true);
    expect(matchesLinkedEpisode(ep, { ...ref, direction: "-" })).toBe(false);
    expect(matchesLinkedEpisode({ ...ep, input_id: "other" }, ref)).toBe(false);
  });
});
