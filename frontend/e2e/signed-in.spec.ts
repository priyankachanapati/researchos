import { clerk } from "@clerk/testing/playwright";
import { expect, test } from "@playwright/test";
import { E2E_EMAIL } from "./global.setup";

const TITLE = `E2E project ${Date.now()}`;

test.describe.serial("signed-in researcher", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/");
    await clerk.signIn({ page, emailAddress: E2E_EMAIL });
  });

  test("creates a project and sees every workspace tab", async ({ page }) => {
    await page.goto("/projects/new");
    await page.getByPlaceholder(/Does reciprocal-rank fusion/).fill("Does feature scaling change k-NN accuracy on small tabular datasets?");
    await page.getByPlaceholder("Hybrid retrieval for documentation RAG").fill(TITLE);
    await page.getByText("AI / ML research", { exact: true }).click();
    await page.getByRole("button", { name: "Create project" }).click();
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}$/);
    await expect(page.getByRole("heading", { name: TITLE })).toBeVisible();
    await expect(page.getByRole("button", { name: "Start research" })).toBeVisible();

    const tabs: [string, RegExp][] = [
      ["Research plan", /No research plan yet/],
      ["Results", /No results yet/],
      ["Report", /No report yet/],
      ["Energy", /Nothing measured yet/],
      ["Agent activity", /No agent activity yet/],
    ];
    for (const [tab, text] of tabs) {
      await page.getByRole("link", { name: tab, exact: true }).click();
      await expect(page.getByText(text).first()).toBeVisible();
    }
  });

  test("finds the project in the list and deletes it after confirming", async ({ page }) => {
    await page.goto("/projects");
    await expect(page.getByRole("link", { name: TITLE }).first()).toBeVisible();
    // delete this run's project, and any left behind by an earlier failed run
    for (;;) {
      await page.goto("/projects");
      const link = page.getByRole("link", { name: /^E2E project \d+/ }).first();
      if ((await link.count()) === 0) break;
      const title = (await link.innerText()).trim().split("\n")[0];
      await link.click();
      await page.getByRole("button", { name: `Actions for ${title}` }).click();
      await page.getByRole("menuitem", { name: /Delete/ }).click();
      await expect(page.getByRole("alertdialog")).toContainText("cannot be undone");
      await page.getByRole("button", { name: "Delete permanently" }).click();
      await expect(page).toHaveURL(/\/projects$/);
    }
    await expect(page.getByRole("link", { name: TITLE })).toHaveCount(0);
  });

  test("approvals inbox and knowledge base load", async ({ page }) => {
    await page.goto("/approvals");
    await expect(page.getByRole("heading", { name: /approvals/i }).first()).toBeVisible();
    await page.goto("/knowledge");
    await expect(page.getByRole("heading", { name: "Ask the documentation" }).first()).toBeVisible();
  });
});
