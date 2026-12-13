import { expect, test } from "@playwright/test";

test("overview, collapsed sidebar, themes and mobile navigation", async ({ page }) => {
  await page.goto("/overview");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByText("healthy", { exact: true })).toHaveCount(3);
  await page.screenshot({ path: test.info().outputPath("desktop-overview.png"), fullPage: true });
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
  await page.getByLabel("Theme").selectOption("dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByText("healthy", { exact: true })).toHaveCount(3);
  await page.screenshot({ path: test.info().outputPath("desktop-dark.png"), fullPage: true });
  await page.getByLabel("Theme").selectOption("light");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("navigation").getByRole("link", { name: "Knowledge Brain" }).click();
  await expect(page.getByRole("heading", { name: "Knowledge Brain" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Open navigation" })).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#sidebar")).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: test.info().outputPath("mobile-knowledge.png"), fullPage: true });
});

test("ingestion, source citation, invalid URL and expert review", async ({ page }) => {
  await page.goto("/knowledge");
  await page.getByLabel("Document", { exact: true }).setInputFiles({ name: "fixture.txt", mimeType: "text/plain",
    buffer: Buffer.from("Directory profile logo setup is available in the design settings. Upload a profile logo before publishing your profile.") });
  await page.getByRole("button", { name: "Index document" }).click();
  await expect(page.getByRole("link", { name: "Open indexed text" })).toBeVisible();
  await page.getByLabel("Public URL").fill("http://127.0.0.1:18101/");
  await page.getByRole("button", { name: "Index URL" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByLabel("Question").fill("How do members upload a profile logo?");
  await page.getByRole("button", { name: "Ask Knowledge Brain" }).click();
  await expect(page.getByText("Grounded answer", { exact: false })).toBeVisible();
  await expect(page.locator(".chat-sources a").first()).toHaveAttribute("href", /\/source$|support\.brilliantdirectories\.com/);
  await page.getByText("Rate or correct this answer").click();
  await page.getByLabel("Your name").fill("Synthetic expert");
  await page.getByLabel("Suggested correction").fill("Members upload a logo from the directory design settings.");
  await page.getByRole("button", { name: "Record feedback" }).click();
  await expect(page.getByText("Feedback sent to expert review.")).toBeVisible();
  await page.getByLabel("Expert token").fill("invalid");
  await page.getByRole("button", { name: "Load review queue" }).click();
  await expect(page.getByText("Expert authorization required")).toBeVisible();
  await page.getByLabel("Expert token").fill("synthetic-expert-token-for-e2e");
  await page.getByRole("button", { name: "Load review queue" }).click();
  await page.getByRole("button", { name: "Review", exact: true }).first().click();
  await page.getByLabel("Reviewer name").fill("Synthetic expert");
  await page.getByLabel("Verified correction").fill("Upload the member logo in the directory design settings.");
  await page.getByRole("button", { name: "Approve correction" }).click();
  await expect(page.getByText("Review approved.")).toBeVisible();
});

test("Inbox draft editing, authorization failure and simulated sending", async ({ page }) => {
  await page.goto("/inbox");
  await page.getByLabel("Category").selectOption("inquiry");
  await page.getByRole("button", { name: /API pricing/i }).click();
  await page.getByLabel("Reviewer token").fill("synthetic-inbox-token-for-e2e");
  await page.getByRole("button", { name: "Classify", exact: true }).click();
  await page.getByRole("button", { name: "Generate draft" }).click();
  await expect(page.getByText("Version 1 · draft", { exact: false })).toBeVisible();
  await expect(page.getByRole("link", { name: "Synthetic directory guide" }).first()).toBeVisible();
  await page.getByLabel("Draft reply").fill("A synthetic reviewer response for testing.");
  await page.getByRole("button", { name: "Save edit" }).click();
  await expect(page.getByText("Version 2 · draft", { exact: false })).toBeVisible();
  await page.getByLabel("Reviewer name").fill("Synthetic reviewer");
  await page.getByLabel("Reviewer token").fill("invalid");
  await page.getByRole("button", { name: "Approve and simulate send" }).click();
  await expect(page.getByText("Reviewer token required")).toBeVisible();
  await page.getByLabel("Reviewer token").fill("synthetic-inbox-token-for-e2e");
  await page.getByRole("button", { name: "Approve and simulate send" }).click();
  await expect(page.getByText("Version 2 · sent", { exact: false })).toBeVisible();
  await page.getByLabel("Category").selectOption("request");
  await page.getByRole("button", { name: "Invoice copy request" }).click();
  await page.getByRole("button", { name: "Classify", exact: true }).click();
  await expect(page.locator(".badge-danger").filter({ hasText: "high" }).last()).toBeVisible();
  await page.getByRole("button", { name: "Generate draft" }).click();
  await expect(page.getByText(/Version 1 · draft/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve and simulate send" })).toBeVisible();
});

test("meeting requirements, estimates and mandatory proposal approval", async ({ page, request }) => {
  await page.goto("/meeting");
  await page.getByLabel("Title", { exact: true }).fill("Synthetic directory planning");
  await page.getByLabel("Transcript source").selectOption("synthetic");
  await page.getByLabel("Transcript text").fill("Client: Members must be able to upload a logo to their profile.");
  await page.getByRole("button", { name: "Create meeting" }).click();
  await page.getByRole("button", { name: "Process transcripts with Gemini" }).click();
  await expect(page.getByText("Members can upload a profile logo.", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("Configure and document:", { exact: false }).first()).toBeVisible();
  const list = await (await request.get("/api/mi/api/v1/meetings")).json();
  const rows = await (await request.get("/api/mi/api/v1/meetings/" + list[0].id + "/proposals")).json();
  const fail = await request.post("/api/mi/api/v1/proposals/" + rows[0].id + "/deliver", {
    headers: { "X-MI-Review-Token": "synthetic-meeting-token-for-e2e" },
  });
  expect(fail.status()).toBe(409);
  await page.getByLabel("Reviewer name").fill("Synthetic reviewer");
  await page.getByLabel("Reviewer token").fill("synthetic-meeting-token-for-e2e");
  await page.getByRole("button", { name: "Approve proposal" }).click();
  await page.getByRole("button", { name: "Simulate delivery" }).click();
  await expect(page.getByText("Version 1 · delivered", { exact: false })).toBeVisible();

  await page.getByLabel("Title", { exact: true }).fill("Synthetic directory follow-up");
  await page.getByLabel("Follow-up to").selectOption({ label: "Synthetic directory planning" });
  await page.getByLabel("Transcript text").fill("Clients need a privacy link in the directory footer.");
  await page.getByRole("button", { name: "Create meeting" }).click();
  await page.getByRole("button", { name: "Process transcripts with Gemini" }).click();
  await expect(page.getByRole("heading", { name: "Follow-up scope changes" })).toBeVisible();
  await expect(page.getByText("Added · Add a privacy link to the directory footer.")).toBeVisible();
  await expect(page.getByText(/Additional quotation/)).toBeVisible();
});

test("evaluation history and operator-gated workspace settings", async ({ page }) => {
  await page.goto("/eval");
  await page.getByRole("button", { name: "Run retrieval benchmark" }).click();
  await expect(page.getByText("Recall@5", { exact: true })).toBeVisible({ timeout: 25000 });
  await page.getByLabel("Operator token").fill("synthetic-expert-token-for-e2e");
  await page.getByRole("button", { name: "Compare Gemini and NVIDIA" }).click();
  await expect(page.getByText("Pass", { exact: true })).toHaveCount(2);
  await page.reload();
  await page.getByText(/Knowledge retrieval/).first().click();
  await expect(page.getByText("Recall@5", { exact: true })).toBeVisible();
  await page.getByRole("navigation").getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Company name").fill("Synthetic Company");
  await page.getByLabel("Default hourly rate (USD)").fill("175");
  await page.getByLabel("Operator token").fill("wrong");
  await page.getByRole("button", { name: "Save workspace controls" }).click();
  await expect(page.getByText("Expert authorization required")).toBeVisible();
  await page.getByLabel("Operator token").fill("synthetic-expert-token-for-e2e");
  await page.getByRole("button", { name: "Save workspace controls" }).click();
  await expect(page.getByText("Workspace controls saved.")).toBeVisible();
  await expect(page.getByText("Synthetic Company", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Default hourly rate (USD)")).toHaveValue("175");
});
