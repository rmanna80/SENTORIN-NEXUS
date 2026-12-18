/**
 * Why a request to the API failed outright. The browser gives no reason when a fetch fails: the API may not be
 * listening at that address, or it may be running and refusing this page's address (CORS), and both look the same.
 * Asking again in no-cors mode tells them apart: an answer, even an unreadable one, means something is listening.
 */
export async function unreachableMessage(
  apiBase: string,
  pageOrigin: string = typeof window !== "undefined" ? window.location.origin : "",
  probe: typeof fetch = fetch,
): Promise<string> {
  try {
    await probe(apiBase + "/api/v1/system/health", { mode: "no-cors", cache: "no-store" });
    return `The NEXUS API at ${apiBase} is running but does not accept requests from this page (${pageOrigin}). ` +
      `Add ${pageOrigin} to NEXUS_CORS_ORIGINS in .env and restart the API.`;
  } catch {
    return `Nothing answered at ${apiBase}. Check that the API is running and that its terminal shows no start-up error. ` +
      `If that address is not localhost, start the API with --host 0.0.0.0 so it listens on it.`;
  }
}
