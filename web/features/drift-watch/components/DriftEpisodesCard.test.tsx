import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DriftWatchEpisode, DriftWatchInput } from "@/features/drift-watch/api/driftWatch";
import { DriftEpisodesCard } from "@/features/drift-watch/components/DriftEpisodesCard";
import { episodeKey } from "@/features/drift-watch/lib/driftSeries";

vi.mock("@/lib/useScope", () => ({
  useScope: vi.fn(() => ({ tenant: "tenant_1", gh: "gh_A" })),
}));

const ep = (
  id: string,
  inputId: string,
  firstDetected: string,
  extra: Partial<DriftWatchEpisode> = {},
): DriftWatchEpisode => ({
  input_id: inputId,
  episode_id: id,
  target_channel: `chan_${inputId}`,
  direction: "+",
  first_detected_ts: firstDetected,
  last_confirmed_ts: firstDetected,
  input_status_at_detection: "armed",
  ongoing: false,
  armed: true,
  ...extra,
});

const input = (id: string, status: string): DriftWatchInput => ({
  input_id: id,
  kind: "paired_probes",
  target_channel: `chan_${id}`,
  status,
  status_reason: "",
  updated_at: "2026-12-01T00:00:00Z",
});

const EPISODES = [
  ep("e_ended_new", "in_a", "2026-11-20T00:00:00Z"),
  ep("e_ongoing_old", "in_b", "2026-09-01T00:00:00Z", { ongoing: true }),
  ep("e_ended_old", "in_b", "2026-10-01T00:00:00Z"),
  ep("e_gone", "in_gone", "2026-08-01T00:00:00Z", { input_status_at_detection: "shadow" }),
];
const INPUTS = [input("in_a", "uncalibrated"), input("in_b", "armed")];

function fetchRouter(url: string) {
  const payload = url.includes("/series")
    ? {
        input_id: "x",
        kind: "paired_probes",
        target_channel: "chan_x",
        unit: "u",
        status: "armed",
        alert_state: "enabled",
        min_shift: 0.3,
        alert_floor: 0.5,
        window_start: "2026-06-01T00:00:00Z",
        window_end: "2026-12-01T00:00:00Z",
        points: [],
        episodes: [],
        replay_mismatch: 0,
        reason: null,
      }
    : {};
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(payload) });
}

function renderCard(
  props: Partial<Parameters<typeof DriftEpisodesCard>[0]> = {},
  searchParams = "",
) {
  const fetchMock = vi.fn((url: string) => fetchRouter(String(url)));
  vi.stubGlobal("fetch", fetchMock);
  const onOpenEpisode = vi.fn();
  const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate} hasMemory>
        <DriftEpisodesCard
          episodes={EPISODES}
          inputs={INPUTS}
          isLoading={false}
          error={null}
          linkedKey={null}
          onOpenEpisode={onOpenEpisode}
          {...props}
        />
      </NuqsTestingAdapter>
    </QueryClientProvider>,
  );
  return { fetchMock, onOpenEpisode, onUrlUpdate };
}

const rows = () => screen.getAllByTestId("drift-episode-row");
const rowChannels = () =>
  rows().map((row) => within(row).getByTestId("episode-open").textContent ?? "");
const rowFor = (e: DriftWatchEpisode) => {
  const key = episodeKey(e.input_id, e.direction, e.first_detected_ts);
  const row = rows().find((r) => r.dataset.episodeKey === key);
  if (!row) throw new Error(`no row for ${key}`);
  return row;
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DriftEpisodesCard", () => {
  it("renders the seven column headers", () => {
    renderCard();
    const card = screen.getByTestId("episodes-card");
    expect(card.textContent).toContain("Episodes to review");
    const headers = within(screen.getByTestId("episodes-table"))
      .getAllByRole("columnheader")
      .map((th) => th.textContent);
    expect(headers).toEqual([
      "First detected",
      "Channel",
      "Direction",
      "Offset",
      "Last 13 weeks",
      "Input status",
      "Review",
    ]);
  });

  it("lists ongoing episodes first", () => {
    renderCard({}, "?driftShow=all");
    // The ongoing episode is the oldest, yet it leads; the rest are newest first.
    expect(rows().map((r) => r.dataset.episodeKey)).toEqual(
      [EPISODES[1], EPISODES[0], EPISODES[2], EPISODES[3]].map((e) =>
        episodeKey(e.input_id, e.direction, e.first_detected_ts),
      ),
    );
  });

  it("filters to ongoing episodes from driftShow in the URL", () => {
    renderCard({}, "?driftShow=ongoing");
    expect(rows()).toHaveLength(1);
    expect(rowChannels()).toEqual(["chan_in_b"]);
    expect(screen.getByTestId("filter-show-ongoing").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("filter-show-all").getAttribute("aria-pressed")).toBe("false");
  });

  it("shows only ongoing episodes when the URL has no driftShow", () => {
    renderCard({}, "");
    expect(rows()).toHaveLength(1);
    expect(rowChannels()).toEqual(["chan_in_b"]);
    expect(screen.getByTestId("filter-show-ongoing").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("filter-show-all").getAttribute("aria-pressed")).toBe("false");
  });

  it("writes driftShow=all when All is clicked and removes it for Ongoing", async () => {
    const { onUrlUpdate } = renderCard({}, "");
    fireEvent.click(screen.getByTestId("filter-show-all"));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get("driftShow")).toBe("all");
    await waitFor(() => expect(rows()).toHaveLength(4));

    fireEvent.click(screen.getByTestId("filter-show-ongoing"));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(2));
    expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has("driftShow")).toBe(false);
    await waitFor(() => expect(rows()).toHaveLength(1));
  });

  it("keeps the linked ended episode visible under the default filter", () => {
    const linked = EPISODES[2];
    renderCard(
      { linkedKey: episodeKey(linked.input_id, linked.direction, linked.first_detected_ts) },
      "",
    );
    expect(rows().map((r) => r.dataset.episodeKey)).toEqual(
      [EPISODES[1], linked].map((e) => episodeKey(e.input_id, e.direction, e.first_detected_ts)),
    );
    expect(rowFor(linked).dataset.linked).toBe("true");
  });

  it("writes driftInput when an input is chosen", async () => {
    const { onUrlUpdate } = renderCard({}, "?driftShow=all");
    const select = screen.getByTestId("filter-input") as HTMLSelectElement;
    expect([...select.options].map((o) => o.textContent)).toEqual([
      "All inputs",
      "chan_in_a",
      "chan_in_b",
      "chan_in_gone",
    ]);
    fireEvent.change(select, { target: { value: "in_a" } });
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    const last = onUrlUpdate.mock.calls.at(-1)?.[0];
    expect(last?.searchParams.get("driftInput")).toBe("in_a");
    await waitFor(() => expect(rowChannels()).toEqual(["chan_in_a"]));
  });

  it("shows an unknown input filter value instead of All inputs", () => {
    renderCard({}, "?driftInput=in_unlisted");
    const select = screen.getByTestId("filter-input") as HTMLSelectElement;
    expect(select.value).toBe("in_unlisted");
    const unknown = screen.getByTestId("filter-input-unknown") as HTMLOptionElement;
    expect(unknown.selected).toBe(true);
    expect(select.selectedOptions[0]).toBe(unknown);
    expect(unknown.textContent).toContain("Unknown input");
    cleanup();

    renderCard({}, "?driftInput=in_b");
    expect((screen.getByTestId("filter-input") as HTMLSelectElement).value).toBe("in_b");
    expect(screen.queryByTestId("filter-input-unknown")).toBeNull();
  });

  it("shows the filter-empty state and resets both filters", async () => {
    const { onUrlUpdate } = renderCard({}, "?driftShow=ongoing&driftInput=in_a");
    expect(screen.queryByTestId("episodes-table")).toBeNull();
    expect(screen.getByTestId("episodes-filter-empty").textContent).toContain(
      "No episodes match the filter.",
    );
    expect(screen.getByTestId("filter-reset").textContent).toBe("Reset filters");
    fireEvent.click(screen.getByTestId("filter-reset"));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    const last = onUrlUpdate.mock.calls.at(-1)?.[0];
    expect(last?.searchParams.get("driftShow")).toBe("all");
    expect(last?.searchParams.has("driftInput")).toBe(false);
    await waitFor(() => expect(rows()).toHaveLength(4));
  });

  it("says no ongoing episodes and shows all from the empty default view", async () => {
    const ended = [EPISODES[0], EPISODES[2], EPISODES[3]];
    const { onUrlUpdate } = renderCard({ episodes: ended }, "");
    expect(screen.queryByTestId("episodes-table")).toBeNull();
    const empty = screen.getByTestId("episodes-filter-empty");
    expect(empty.textContent).toContain("No ongoing episodes.");
    expect(empty.textContent).not.toContain("No episodes match the filter.");
    expect(screen.getByTestId("filter-reset").textContent).toBe("Show all episodes");
    fireEvent.click(screen.getByTestId("filter-reset"));
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    const last = onUrlUpdate.mock.calls.at(-1)?.[0];
    expect(last?.searchParams.get("driftShow")).toBe("all");
    expect(last?.searchParams.has("driftInput")).toBe(false);
    await waitFor(() => expect(rows()).toHaveLength(3));
  });

  it("opens an episode on a row click", () => {
    const { onOpenEpisode } = renderCard({}, "?driftShow=all");
    fireEvent.click(rowFor(EPISODES[0]).querySelector("td") as HTMLElement);
    expect(onOpenEpisode).toHaveBeenCalledTimes(1);
    expect(onOpenEpisode).toHaveBeenCalledWith(EPISODES[0]);

    fireEvent.click(within(rowFor(EPISODES[2])).getByTestId("episode-open"));
    expect(onOpenEpisode).toHaveBeenCalledTimes(2);
    expect(onOpenEpisode).toHaveBeenLastCalledWith(EPISODES[2]);
  });

  it("does not open an episode when a review button is clicked", async () => {
    const { onOpenEpisode, fetchMock } = renderCard({}, "?driftShow=all");
    fireEvent.click(within(rowFor(EPISODES[0])).getByTestId("feedback-confirmed"));
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith("/feedback"))).toBe(true),
    );
    expect(onOpenEpisode).not.toHaveBeenCalled();
  });

  it("shows the input's current status and falls back to the status at detection", () => {
    renderCard({}, "?driftShow=all");
    // in_a is uncalibrated now, though its episode was detected while armed.
    const current = within(rowFor(EPISODES[0])).getByTestId("episode-input-status");
    expect(current.textContent).toBe("uncalibrated");
    expect(current.querySelector("[data-severity]")?.getAttribute("data-severity")).toBe("warning");
    // in_gone is not in the inputs list: its status at detection is shown.
    const fallback = within(rowFor(EPISODES[3])).getByTestId("episode-input-status");
    expect(fallback.textContent).toBe("shadow");
  });

  it("dims shadow episodes and marks the linked row", () => {
    const shadow = ep("e_shadow", "in_a", "2026-07-01T00:00:00Z", { armed: false });
    const linked = EPISODES[2];
    renderCard(
      {
        episodes: [...EPISODES, shadow],
        linkedKey: episodeKey(linked.input_id, linked.direction, linked.first_detected_ts),
      },
      "?driftShow=all",
    );
    const dim = rowFor(shadow);
    expect(dim.dataset.armed).toBe("false");
    expect(dim.className).toContain("opacity-60");
    expect(rowFor(EPISODES[0]).className).not.toContain("opacity-60");

    expect(rowFor(linked).dataset.linked).toBe("true");
    expect(rows().filter((r) => r.dataset.linked === "true")).toHaveLength(1);
  });
});
