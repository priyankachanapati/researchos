import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch } from "@/lib/api";

const token = async () => "tok_123";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("apiFetch", () => {
  beforeEach(() => vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test/"));
  afterEach(() => vi.unstubAllEnvs());

  it("sends the Clerk token as a Bearer header and parses JSON", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, { ok: true }));
    const result = await apiFetch<{ ok: boolean }>("/v1/me", token, {}, fetchImpl);
    expect(result).toEqual({ ok: true });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api.test/v1/me");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tok_123");
  });

  it("refuses to call the API without a session token", async () => {
    const fetchImpl = vi.fn();
    await expect(apiFetch("/v1/me", async () => null, {}, fetchImpl)).rejects.toMatchObject({ status: 401 });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("surfaces FastAPI error details", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(404, { detail: "Project not found" }));
    await expect(apiFetch("/v1/projects/x", token, {}, fetchImpl)).rejects.toEqual(
      new ApiError(404, "Project not found"),
    );
  });

  it("surfaces the first validation message", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(422, { detail: [{ msg: "String should have at least 3 characters" }] }));
    await expect(apiFetch("/v1/projects", token, { method: "POST", body: "{}" }, fetchImpl)).rejects.toMatchObject({
      status: 422,
      message: "String should have at least 3 characters",
    });
  });

  it("reports network failures clearly", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });
    await expect(apiFetch("/v1/me", token, {}, fetchImpl)).rejects.toMatchObject({ status: 0 });
  });

  it("handles 204 No Content", async () => {
    const fetchImpl = vi.fn(async () => new Response(null, { status: 204 }));
    await expect(apiFetch("/v1/projects/x", token, { method: "DELETE" }, fetchImpl)).resolves.toBeUndefined();
  });
});
