import { expect, test } from "@playwright/test";

test("landing page renders with security headers", async ({ page }) => {
  const response = await page.goto("/");
  expect(response?.status()).toBe(200);
  const h = response!.headers();
  expect(h["x-frame-options"]).toBe("DENY");
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["content-security-policy"]).toContain("frame-ancestors 'none'");
  await expect(page.getByRole("link", { name: /sign in|get started/i }).first()).toBeVisible();
});

test("protected pages send signed-out visitors to sign in", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/sign-in/);
});

test("the API rejects requests without a session", async ({ request }) => {
  const r = await request.get("http://localhost:8000/v1/projects");
  expect(r.status()).toBe(401);
  expect(r.headers()["cache-control"]).toBe("no-store");
});
