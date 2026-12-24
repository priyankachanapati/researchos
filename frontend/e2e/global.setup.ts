import { loadEnvConfig } from "@next/env";
import { clerkSetup } from "@clerk/testing/playwright";

export const E2E_EMAIL = "researchos-e2e+clerk_test@example.com";

/** Loads .env.local, gets a Clerk testing token, and makes sure the dev-only test user exists. */
export default async function globalSetup() {
  loadEnvConfig(process.cwd());
  const secret = process.env.CLERK_SECRET_KEY;
  if (!secret?.startsWith("sk_test_")) throw new Error("E2E needs a Clerk development secret key in .env.local");
  process.env.CLERK_PUBLISHABLE_KEY ??= process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;
  await clerkSetup();

  const headers = { Authorization: `Bearer ${secret}`, "Content-Type": "application/json" };
  const found = await fetch(
    `https://api.clerk.com/v1/users?email_address=${encodeURIComponent(E2E_EMAIL)}`,
    { headers },
  ).then((r) => r.json());
  if (!Array.isArray(found) || found.length === 0) {
    const created = await fetch("https://api.clerk.com/v1/users", {
      method: "POST",
      headers,
      body: JSON.stringify({ email_address: [E2E_EMAIL], first_name: "E2E", last_name: "Tester", skip_password_requirement: true }),
    });
    if (!created.ok) throw new Error(`Could not create the E2E test user (${created.status})`);
  }
}
