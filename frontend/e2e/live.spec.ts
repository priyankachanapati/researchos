import { clerk } from "@clerk/testing/playwright";
import { expect, test } from "@playwright/test";
import { E2E_EMAIL } from "./global.setup";
import { deleteProjects } from "./helpers";

/**
 * Live end-to-end checks: these call the real LLM providers (Groq → Gemini) through the API and the
 * agent worker, so they use free-tier quota and take a few minutes. Opt in with `npm run e2e:live`
 * (E2E_LIVE=1). The research run is cancelled at the plan gate and its project deleted afterwards.
 */
test.skip(!process.env.E2E_LIVE, "live checks run only with E2E_LIVE=1 (npm run e2e:live)");

const TITLE = `E2E live ${Date.now()}`;

test.describe.serial("live agents", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
    await clerk.signIn({ page, emailAddress: E2E_EMAIL });
  });

  test("the knowledge base gives a grounded, cited answer", async ({ page }) => {
    test.setTimeout(180_000);
    await page.goto("/knowledge");
    await page.getByLabel("Question").fill("How do I standardize features with StandardScaler in scikit-learn?");
    await page.getByRole("button", { name: "Ask" }).click();
    await expect(page.getByText("Grounded answer").first()).toBeVisible({ timeout: 150_000 });
  });

  test("a research run produces a checked plan and waits for approval", async ({ page }) => {
    test.setTimeout(420_000);
    await deleteProjects(page, "E2E live", /^E2E live \d+$/); // leftovers from an interrupted earlier run
    await page.goto("/projects/new");
    await page
      .getByPlaceholder(/Does reciprocal-rank fusion/)
      .fill("Does standardizing features improve k-NN classification accuracy on small tabular datasets?");
    await page.getByPlaceholder("Hybrid retrieval for documentation RAG").fill(TITLE);
    await page.getByText("AI / ML research", { exact: true }).click();
    await page.getByRole("button", { name: "Create project" }).click();
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}$/);

    await page.getByRole("button", { name: "Start research" }).click();
    // The worker claims the job, the Planning agent drafts a plan, the rules check it, and the run pauses.
    await expect(page.getByText("The research plan is ready for your review.")).toBeVisible({ timeout: 360_000 });

    // the tab's accessible name carries its state ("Research plan approval pending")
    await page.getByRole("link", { name: /^Research plan/ }).first().click();
    await expect(page.getByText(/Research plan · v\d+/)).toBeVisible();
    await expect(page.getByText("Rule checks").first()).toBeVisible();

    expect(await deleteProjects(page, "E2E live", /^E2E live \d+$/)).toBe(1);
  });
});
