import { expect, type Page } from "@playwright/test";

interface ListedProject {
  id: string;
  title: string;
  status: string;
}

const API = process.env.E2E_API_URL ?? "http://localhost:8000";

/** Lists the signed-in user's projects matching a search, straight from the API (no UI timing involved). */
export async function listProjects(page: Page, q: string): Promise<ListedProject[]> {
  if (!page.url().startsWith("http")) await page.goto("/dashboard");
  const token = await page.evaluate(async () => {
    const w = window as unknown as { Clerk?: { session?: { getToken: () => Promise<string | null> } } };
    return (await w.Clerk?.session?.getToken()) ?? null;
  });
  if (!token) throw new Error("not signed in");
  const r = await page.request.get(`${API}/v1/projects?limit=100&q=${encodeURIComponent(q)}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(r.status()).toBe(200);
  return ((await r.json()) as { items: ListedProject[] }).items;
}

/**
 * Deletes, through the UI, every project of the signed-in test user whose title matches `pattern`
 * (cancelling an active run first). Used for this run's projects and leftovers of interrupted runs.
 */
export async function deleteProjects(page: Page, search: string, pattern: RegExp): Promise<number> {
  let deleted = 0;
  for (;;) {
    const project = (await listProjects(page, search)).find((p) => pattern.test(p.title));
    if (!project) return deleted;
    await page.goto(`/projects/${project.id}`);
    await expect(page.getByRole("heading", { name: project.title })).toBeVisible();
    if (project.status === "active") {
      await page.getByRole("button", { name: "Cancel run" }).first().click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Cancel run" }).click();
      await expect(page.getByText("Run cancelled")).toBeVisible();
    }
    await page.getByRole("button", { name: `Actions for ${project.title}` }).click();
    await page.getByRole("menuitem", { name: /Delete/ }).click();
    await expect(page.getByRole("alertdialog")).toContainText("cannot be undone");
    const removed = page.waitForResponse((r) => r.request().method() === "DELETE" && r.url().includes(project.id));
    await page.getByRole("button", { name: "Delete permanently" }).click();
    expect((await removed).status()).toBe(204);
    await expect(page).toHaveURL(/\/projects$/);
    deleted += 1;
  }
}
