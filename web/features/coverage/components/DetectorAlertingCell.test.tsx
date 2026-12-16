import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SiteDetector } from "@/features/coverage/api/coverage";
import { DetectorsSection } from "@/features/coverage/components/DetectorsSection";
import { SessionOperatorProvider } from "@/lib/SessionOperatorContext";

const OPERATOR = "grower@example.test";

function detector(overrides: Partial<SiteDetector>): SiteDetector {
  return {
    detector_id: "range",
    binding_key: "Kas_2_RH",
    state: "alerting",
    state_reason: null,
    alerting_enabled: true,
    muted: false,
    forced_off: false,
    ...overrides,
  };
}

function renderSection(rows: SiteDetector[]) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <SessionOperatorProvider email={OPERATOR}>
        <DetectorsSection
          tenant="tenant_1"
          gh="gh A"
          detectors={rows}
          isLoading={false}
          error={null}
        />
      </SessionOperatorProvider>
    </QueryClientProvider>,
  );
  return invalidate;
}

function row(d: SiteDetector) {
  return screen.getByTestId(`detector-row-${d.detector_id}-${d.binding_key}`);
}

function muteReply(muted: boolean, alertingEnabled: boolean): Response {
  return Response.json({
    tenant_id: "tenant_1",
    greenhouse_id: "gh A",
    detector_id: "range",
    muted,
    muted_by: muted ? OPERATOR : null,
    muted_at: muted ? "2026-12-16T08:00:00Z" : null,
    forced_off: false,
    alerting_enabled: alertingEnabled,
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Detector alerting cell states", () => {
  it("forced off: lock note, no button, server explanation", () => {
    const d = detector({ forced_off: true, alerting_enabled: false, muted: true });
    renderSection([d]);
    const cell = within(row(d));
    expect(cell.getByTestId("detector-alerting")).toHaveTextContent("Forced off by server");
    expect(cell.getByTestId("detector-alerting")).toHaveAttribute(
      "title",
      "Alerting is switched off on the server. Only an admin can change this.",
    );
    expect(cell.getByTestId("detector-forced-off-note")).toHaveTextContent("Locked");
    expect(cell.queryByRole("button")).toBeNull();
  });

  it("off in code: 'Alerting off', no button, title says a mute cannot turn it on", () => {
    const d = detector({ alerting_enabled: false, muted: false });
    renderSection([d]);
    const label = within(row(d)).getByTestId("detector-alerting");
    expect(label).toHaveTextContent("Alerting off");
    expect(label.getAttribute("title")).toContain("cannot turn alerting on");
    expect(within(row(d)).queryByRole("button")).toBeNull();
  });

  it("alerting row: 'Alerting on' with a Mute alerting trigger", () => {
    const d = detector({});
    renderSection([d]);
    expect(within(row(d)).getByTestId("detector-alerting")).toHaveTextContent("Alerting on");
    expect(within(row(d)).queryByTestId("detector-alerting-now")).toBeNull();
    expect(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-trigger")).toHaveTextContent(
      "Mute alerting",
    );
  });

  it.each([
    ["calibrating", null],
    ["shadow", "shadow: budget not yet met"],
  ])("%s row: 'Alerting allowed', shows the state, never claims it alerts", (state, reason) => {
    const d = detector({ state, state_reason: reason });
    renderSection([d]);
    const label = within(row(d)).getByTestId("detector-alerting");
    expect(label).toHaveTextContent("Alerting allowed");
    expect(label).not.toHaveTextContent("Alerting on");
    expect(label.getAttribute("title")).not.toContain("This detector sends alerts");
    expect(within(row(d)).getByTestId("detector-alerting-now")).toHaveTextContent(
      `Not alerting now: ${state}`,
    );
    // The switch still allows alerting, so the mute is still offered.
    expect(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-trigger")).toBeInTheDocument();
  });

  it("muted: 'Muted by operator' with an Unmute trigger", () => {
    const d = detector({ alerting_enabled: false, muted: true });
    renderSection([d]);
    expect(within(row(d)).getByTestId("detector-alerting")).toHaveTextContent("Muted by operator");
    expect(
      within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-unmute-trigger"),
    ).toHaveTextContent("Unmute");
  });

  it("parses an old payload: muted defaults to false, forced_off stays unknown", async () => {
    const { siteDetectorSchema } = await import("@/features/coverage/api/coverage");
    const parsed = siteDetectorSchema.parse({
      detector_id: "range",
      binding_key: "k",
      state: "alerting",
      alerting_enabled: true,
    });
    expect(parsed.muted).toBe(false);
    expect(parsed.forced_off).toBeUndefined();
  });

  it("a payload without forced_off offers no mute button", () => {
    const d = detector({ forced_off: undefined });
    renderSection([d]);
    expect(within(row(d)).getByTestId("detector-alerting")).toHaveTextContent("Alerting unknown");
    expect(within(row(d)).queryByRole("button")).toBeNull();
  });

  it("each row's buttons have a unique accessible name with detector and binding", () => {
    const a = detector({});
    const b = detector({ binding_key: "Kas_3_RH" });
    const c = detector({ detector_id: "flatline", alerting_enabled: false, muted: true });
    renderSection([a, b, c]);
    expect(
      screen.getByRole("button", { name: "Mute alerting: detector range, binding Kas_2_RH" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Mute alerting: detector range, binding Kas_3_RH" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Unmute: detector flatline, binding Kas_2_RH" }),
    ).toBeInTheDocument();
  });

  it("explains under the table that a mute applies to all bindings", () => {
    renderSection([detector({})]);
    expect(screen.getByTestId("detector-mute-help")).toHaveTextContent(
      "all bindings of this detector",
    );
  });
});

describe("Detector mute calls", () => {
  it("mute needs two clicks, then PUTs muted=true with the session operator and refetches", async () => {
    const fetchMock = vi.fn(async () => muteReply(true, false));
    vi.stubGlobal("fetch", fetchMock);
    const d = detector({});
    const invalidate = renderSection([d]);
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-trigger"));
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-confirm"));
    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({
        queryKey: ["coverage", "detectors", "tenant_1", "gh A"],
      }),
    );
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/bff/greenhouses/gh%20A/detectors/range/mute");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body as string)).toEqual({
      tenant_id: "tenant_1",
      muted: true,
      operator_id: OPERATOR,
    });
    expect(within(row(d)).getByTestId("detector-mute-result")).toHaveTextContent("Muted.");
  });

  it("cancel after arming sends nothing", () => {
    const fetchMock = vi.fn(async () => muteReply(true, false));
    vi.stubGlobal("fetch", fetchMock);
    const d = detector({});
    renderSection([d]);
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-trigger"));
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-cancel"));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("unmute needs two clicks, PUTs muted=false and says when alerting can resume", async () => {
    const fetchMock = vi.fn(async () => muteReply(false, true));
    vi.stubGlobal("fetch", fetchMock);
    const d = detector({ alerting_enabled: false, muted: true });
    renderSection([d]);
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-unmute-trigger"));
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-unmute-confirm"));
    await waitFor(() =>
      expect(within(row(d)).getByTestId("detector-mute-result")).toHaveTextContent(
        "Unmuted. Alerting can resume from the next run, and only if the site is within its alert budget.",
      ),
    );
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string)).toMatchObject({ muted: false, operator_id: OPERATOR });
  });

  it("shows the API error inline with role=alert and does not refetch", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ detail: "unknown detector" }, { status: 404 })),
    );
    const d = detector({ alerting_enabled: false, muted: true });
    const invalidate = renderSection([d]);
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-unmute-trigger"));
    fireEvent.click(within(row(d)).getByTestId("detector-mute-range-Kas_2_RH-unmute-confirm"));
    const error = await within(row(d)).findByRole("alert");
    expect(error).toHaveTextContent("unknown detector");
    expect(invalidate).not.toHaveBeenCalled();
  });
});
