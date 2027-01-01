import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { city, pretend, record, run, studio } from "./city";

const answer = (page: Page) => page.locator(".answer");

test("sends you to the closest good bet", async ({ page }) => {
  await pretend(page);
  await page.goto("/");
  await expect(answer(page).getByRole("heading")).toHaveText("Go to Third Ave & C St");
  await expect(answer(page).getByRole("listitem")).toHaveCount(6);
});

test("a risky station shows a safer one nearby", async ({ page }) => {
  await pretend(page);
  await page.goto("/");
  await page.getByRole("button", { name: /Second Ave & B St/ }).click();
  await page.getByLabel("Minutes until I'm there").fill("20");
  await expect(answer(page)).toContainText("Probably not. Pick another station.");
  await page.getByRole("button", { name: /Third Ave & C St.*Safer/ }).click();
  await expect(answer(page)).toContainText("Good bet. Go there.");
  await page.getByRole("button", { name: "All stations near you" }).click();
  await expect(answer(page).getByRole("listitem")).toHaveCount(6);
});

test("time, bike or dock, and how many change the question", async ({ page }) => {
  await pretend(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Free dock" }).click();
  await page.getByRole("button", { name: "3", exact: true }).click();
  await page.getByLabel("Minutes until I'm there").fill("25");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "I need 3 free docks in 25 minutes",
  );
  await expect(answer(page).getByRole("listitem").first()).toContainText("20 free docks now");
});

test("says so when the data is late", async ({ page }) => {
  await pretend(page, { "/api/city": city(12) });
  await page.goto("/");
  await expect(page.getByText("Late: bikes counted 12 minutes ago")).toBeVisible();
});

test("explains when there is no prediction yet", async ({ page }) => {
  await pretend(page, { "/api/city": undefined });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("No predictions right now", {
    timeout: 10_000,
  });
});

test("the track record shows live answers and what happened", async ({ page }) => {
  await pretend(page);
  await page.goto("/#record");
  await expect(page.getByText("24,000 predictions since Dec 30")).toBeVisible();
  await expect(page.getByText("70 of 200 warnings came true")).toBeVisible();
  await expect(page.locator(".replay li.empty")).toHaveCount(0);
  await page.getByRole("button", { name: "30 minutes later" }).click();
  await expect(page.locator(".replay li.empty")).toHaveCount(1);
});

test("the track record also works before the first check", async ({ page }) => {
  await pretend(page, {
    "/api/record": { ...record(), live: [], days: [], since: null, replay: null },
  });
  await page.goto("/#record");
  await expect(page.getByText("No live answers are checked yet.")).toBeVisible();
});

test("the route shows live facts, and which stop is late", async ({ page }) => {
  await pretend(page);
  await page.goto("/#inside");
  await page.getByRole("button", { name: "Street" }).click();
  await expect(page.getByText("36,040 bikes parked at 2,442 open stations")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check (late)" })).toBeVisible();
});

test("a new version goes live only after a second yes", async ({ page }) => {
  await pretend(page);
  const pressed: string[] = [];
  await page.route("**/api/studio/arrivals/**", (route) => {
    const sent = route.request();
    pressed.push(`${sent.method()} ${new URL(sent.url()).pathname}`);
    expect(sent.headers()["x-bike-finder"]).toBe("1");
    return route.fulfill({ json: { run: "abc" } });
  });
  await page.goto("/#models");
  await expect(page.getByText("30 of 72 hours. Better wait")).toBeVisible();
  await expect(page.getByText("In the live city, on the same 360,000 moments.")).toBeVisible();
  await page.getByRole("button", { name: "Put version 4 live" }).click();
  expect(pressed).toEqual([]);
  await page.getByRole("button", { name: "Yes, go live" }).click();
  await expect.poll(() => pressed).toEqual(["POST /api/studio/arrivals/live/4"]);
});

test("you can go back to an older version, but not to one that failed", async ({ page }) => {
  await pretend(page);
  await page.route("**/api/studio/arrivals/live/1", (route) =>
    route.fulfill({ status: 503, json: { detail: "Dagster is off." } }),
  );
  await page.goto("/#models");
  await expect(page.getByRole("button", { name: "Go back to it" })).toHaveCount(1);
  await page.getByRole("button", { name: "Go back to it" }).click();
  await page.getByRole("button", { name: "Sure? Put it live" }).click();
  await expect(page.getByRole("alert")).toContainText("Dagster is off.");
});

test("shows how far a training is", async ({ page }) => {
  const steps = { check: "done", train: "running", compare: "waiting", save: "waiting" } as const;
  const busy = run({ state: "running", ended: null, steps });
  await pretend(page, { "/api/studio": studio({ hours: 170, runs: [busy] }) });
  await page.goto("/#models");
  await expect(page.getByRole("heading", { name: "A training is running" })).toBeVisible();
  await expect(page.locator(".route .running")).toHaveText("Trainbusy");
  await expect(page.getByRole("button", { name: "Train now" })).toHaveCount(0);
});

test("the copy in Kubernetes shows versions, but cannot train", async ({ page }) => {
  await pretend(page, { "/api/studio": studio({ hours: null }) });
  await page.goto("/#models");
  await expect(page.getByText("This copy of the app has no readings")).toBeVisible();
  await expect(page.getByText("hours are recorded")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "All versions" })).toBeVisible();
});

test("says why a training stopped, and lets you try again", async ({ page }) => {
  const problem = "A reading has 800 stations.";
  const failed = run({ state: "failed", steps: { check: "failed" }, problem });
  await pretend(page, { "/api/studio": studio({ hours: 170, runs: [failed] }) });
  await page.goto("/#models");
  await expect(page.getByText(problem)).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
});

test("the page Models also works when Dagster and MLflow are off", async ({ page }) => {
  const off = studio({ dagster: null, mlflow: null, models: [], runs: [] });
  await pretend(page, { "/api/studio": off });
  await page.goto("/#models");
  await expect(page.getByRole("status")).toContainText("Dagster and MLflow are off.");
});

test("you can go through all pages, without a crash or sideways scrolling", async ({ page }) => {
  const crashes: Error[] = [];
  page.on("pageerror", (problem) => crashes.push(problem));
  await pretend(page);
  await page.goto("/");
  for (const name of ["Track record", "Models", "How it works", "Find a bike"]) {
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("link", { name, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const extra = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(extra).toBe(0);
    // The menu sticks to the screen, so the check above does not notice when it is too wide
    await expect(page.getByRole("link", { name: "How it works" })).toBeInViewport({ ratio: 1 });
  }
  expect(crashes).toEqual([]);
});

for (const place of ["find", "record", "models", "inside"]) {
  test(`everybody can use the page "${place}"`, async ({ page }) => {
    await pretend(page);
    await page.goto(`/#${place}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    if (place === "models") await expect(page.locator(".decision")).toBeVisible();
    if (place === "record") await expect(page.locator(".replay")).toBeVisible();
    const { violations } = await new AxeBuilder({ page }).exclude("#map").analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
  });
}
