import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { z } from "zod";

import {
  type EpisodeExplanation,
  ExplanationHttpError,
} from "@/features/anomalies/api/explanation";
import { ExplanationDetail } from "@/features/anomalies/components/ExplanationDetail";

const hook = vi.fn();
vi.mock("@/features/anomalies/hooks/useEpisodeExplanation", () => ({
  useEpisodeExplanation: (id: string) => hook(id),
}));

afterEach(cleanup);
beforeEach(() => hook.mockReset());

const explained: EpisodeExplanation = {
  episode_id: "e1",
  status: "explained",
  likely_cause_label: "Vent stuck closed",
  confidence: "medium",
  provider: "anthropic",
  model: "claude-x",
  evidence: { items: [{ ref: "ev1", metric: "humidity", delta: 12.5 }] },
  result: {
    hypotheses: [
      {
        code: "vent",
        label: "Vent stuck closed",
        confidence: "medium",
        supports: ["ev1"],
        contradicts: [],
      },
    ],
    missing_data: [{ what: "Vent position log", why: "not uploaded" }],
    checks: [{ step: "Inspect the vent motor" }],
  },
};

describe("ExplanationDetail", () => {
  it("renders hypotheses, evidence in words, missing data and footer", () => {
    hook.mockReturnValue({ isLoading: false, isError: false, data: explained });
    render(<ExplanationDetail recordId="r1" />);
    const hyp = screen.getByTestId("explanation-hypotheses");
    expect(within(hyp).getByText(/Vent stuck closed/)).toBeTruthy();
    expect(within(hyp).getByText("medium")).toBeTruthy();
    expect(within(hyp).getByText(/metric humidity, delta 12\.50/)).toBeTruthy();
    expect(screen.getByTestId("explanation-missing").textContent).toContain("Vent position log");
    expect(screen.getByText("anthropic / claude-x")).toBeTruthy();
    expect(screen.getByText("AI-generated from summaries of your data")).toBeTruthy();
  });

  it("keeps suggested checks free of buttons and links", () => {
    hook.mockReturnValue({ isLoading: false, isError: false, data: explained });
    render(<ExplanationDetail recordId="r1" />);
    const heading = screen.getByRole("heading", { name: "Suggested checks — not approved" });
    const section = heading.closest("section");
    expect(section?.textContent).toContain("Inspect the vent motor");
    expect(section?.querySelectorAll("button, a, [role=button], [role=link]").length).toBe(0);
  });

  it("shows the reason and missing data for an unknown cause", () => {
    hook.mockReturnValue({
      isLoading: false,
      isError: false,
      data: {
        episode_id: "e1",
        status: "unknown",
        unknown_reason: "Too little context",
        result: { hypotheses: [], missing_data: [{ what: "Outdoor weather" }], checks: [] },
      } satisfies EpisodeExplanation,
    });
    render(<ExplanationDetail recordId="r1" />);
    expect(screen.getByText("Too little context")).toBeTruthy();
    expect(screen.getByText("Outdoor weather")).toBeTruthy();
  });

  it("shows loading, error and empty states", () => {
    hook.mockReturnValue({ isLoading: true, isError: false, data: undefined });
    const { unmount } = render(<ExplanationDetail recordId="r1" />);
    expect(screen.getByTestId("explanation-loading")).toBeTruthy();
    unmount();

    hook.mockReturnValue({ isLoading: false, isError: true, error: new ExplanationHttpError(500) });
    const second = render(<ExplanationDetail recordId="r1" />);
    expect(screen.getByTestId("explanation-error").textContent).toContain("(500)");
    second.unmount();

    hook.mockReturnValue({ isLoading: false, isError: false, data: undefined });
    render(<ExplanationDetail recordId="r1" />);
    expect(screen.getByTestId("explanation-empty")).toBeTruthy();
  });

  it("hides schema and network error details", () => {
    const zodError = z.object({ status: z.string() }).safeParse({ status: 1 }).error;
    for (const error of [zodError, new TypeError("Failed to fetch")]) {
      hook.mockReturnValue({ isLoading: false, isError: true, error });
      const view = render(<ExplanationDetail recordId="r1" />);
      expect(screen.getByTestId("explanation-error").textContent).toBe(
        "Could not load the explanation.",
      );
      view.unmount();
    }
  });

  it("keeps duplicate checks and missing-data rows without duplicate-key warnings", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    hook.mockReturnValue({
      isLoading: false,
      isError: false,
      data: {
        ...explained,
        result: {
          hypotheses: [],
          missing_data: [{ what: "Same gap" }, { what: "Same gap" }],
          checks: [{ step: "Same step" }, { step: "Same step" }],
        },
      } satisfies EpisodeExplanation,
    });
    render(<ExplanationDetail recordId="r1" />);
    expect(screen.getAllByText("Same step").length).toBe(2);
    expect(screen.getAllByText("Same gap").length).toBe(2);
    const dup = spy.mock.calls.filter((c) => String(c[0]).includes("same key"));
    expect(dup.length).toBe(0);
    spy.mockRestore();
  });

  it("shows fixed text for failed and never the stored error", () => {
    hook.mockReturnValue({
      isLoading: false,
      isError: false,
      data: {
        episode_id: "e1",
        status: "failed",
        error: "ProviderError: boom",
      } satisfies EpisodeExplanation,
    });
    const { container } = render(<ExplanationDetail recordId="r1" />);
    expect(screen.getByText("The explanation could not be generated.")).toBeTruthy();
    expect(container.textContent).not.toContain("ProviderError");
  });
});
