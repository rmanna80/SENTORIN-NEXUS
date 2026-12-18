import { describe, expect, it } from "vitest";
import { unreachableMessage } from "./reach";

describe("why the API could not be reached", () => {
  it("says the API refuses this page when it answers a no-cors request", async () => {
    const answers = (async () => new Response(null)) as unknown as typeof fetch;
    const m = await unreachableMessage("http://192.168.1.7:8000", "http://192.168.1.7:3000", answers);
    expect(m).toContain("is running but does not accept requests from this page (http://192.168.1.7:3000)");
    expect(m).toContain("NEXUS_CORS_ORIGINS");
  });
  it("says nothing is listening when the no-cors request fails too", async () => {
    const silent = (async () => { throw new TypeError("Failed to fetch"); }) as unknown as typeof fetch;
    const m = await unreachableMessage("http://192.168.1.7:8000", "http://192.168.1.7:3000", silent);
    expect(m).toContain("Nothing answered at http://192.168.1.7:8000");
    expect(m).toContain("--host 0.0.0.0");
  });
});
