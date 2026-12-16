import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  type EpisodeVerdict,
  submitEpisodeVerdict,
  submitVerdict,
  type VerdictInput,
} from "@/features/feedback/api/feedback";

const fetchMock = vi.fn();

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

function input(kind: VerdictInput["kind"], verdict: EpisodeVerdict): VerdictInput {
  return {
    tenant: "tenant_1",
    kind,
    itemId: "item-1",
    verdict,
    operatorId: "operator_1",
    confidence: 0.85,
  };
}

/** The JSON body of the n-th fetch call. */
function sentBody(call: number): Record<string, unknown> {
  const init = fetchMock.mock.calls[call]?.[1] as RequestInit | undefined;
  return JSON.parse(String(init?.body)) as Record<string, unknown>;
}

const INCIDENT_RESPONSE = {
  status: "feedback_recorded",
  incident_id: "item-1",
  learning_triggered: false,
  progress_to_retrain: "1/50",
};

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("feedback api", () => {
  it("episode verdict sends verdict and no is_true_anomaly", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        status: "verdict_recorded",
        episode_id: "item-1",
        verdict: "unclear",
        learning_triggered: false,
      }),
    );
    const response = await submitEpisodeVerdict(input("episode", "unclear"));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/bff/feedback/episode-verdict");
    const body = sentBody(0);
    expect(body.verdict).toBe("unclear");
    expect(Object.hasOwn(body, "is_true_anomaly")).toBe(false);
    expect(response.verdict).toBe("unclear");
  });

  it("incident verdict maps to is_true_anomaly", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(INCIDENT_RESPONSE));
    fetchMock.mockResolvedValueOnce(jsonResponse(INCIDENT_RESPONSE));

    await submitVerdict(input("incident", "confirmed_anomaly"));
    await submitVerdict(input("incident", "false_positive"));

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/bff/feedback/mark-anomaly");
    expect(sentBody(0).is_true_anomaly).toBe(true);
    expect(sentBody(1).is_true_anomaly).toBe(false);
  });

  it("incident verdict refuses unclear", async () => {
    fetchMock.mockResolvedValue(jsonResponse(INCIDENT_RESPONSE));

    await expect(submitVerdict(input("incident", "unclear"))).rejects.toThrow(Error);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
