import { describe, expect, it } from "vitest";

import {
  alertStateSeverity,
  kindLabel,
  statusSeverity,
} from "@/features/drift-watch/lib/driftInputStatus";

describe("driftInputStatus", () => {
  it("maps kinds and statuses as before", () => {
    expect(kindLabel("paired_probes")).toBe("Paired probes");
    expect(kindLabel("virtual_sensor")).toBe("Predicted from other sensors");
    expect(kindLabel("made_up_kind")).toBe("made_up_kind");

    expect(statusSeverity("armed")).toBe("normal");
    expect(statusSeverity("shadow")).toBe("unclassified");
    expect(statusSeverity("uncalibrated")).toBe("warning");
    expect(statusSeverity("made_up_status")).toBe("unclassified");

    expect(alertStateSeverity("enabled")).toBe("normal");
    expect(alertStateSeverity("suspended")).toBe("warning");
    expect(alertStateSeverity("made_up_state")).toBe("unclassified");
  });
});
