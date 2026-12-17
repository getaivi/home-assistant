import { expect, test } from "./fixtures";

// Custom templates over the real stack: the mock lists widgets and a Live
// Activity made from Discover templates (qa/mock-aivi/mock_aivi/pinned.py)
// and answers the version each pins; the panel builds the form from the
// template's inputs, each with the template's description as its hint.
test.describe("custom templates", () => {
  test("a custom widget's form shows its inputs with their descriptions", async ({
    page,
    panel,
  }) => {
    const card = page.locator(".wcard", { hasText: "Model 3" });
    await panel.open(card);
    await panel.edit(card);
    await expect(page).toHaveURL(/\/aivi\/widget\/ev$/);
    const cars = page.locator('.field[data-key="cars"]');
    await expect(cars.locator(".fhint").first()).toHaveText(
      "One or two cars, in the order the widget shows them.",
    );
    // Each car's own inputs are rows under it, with their descriptions.
    await expect(cars.locator(".fhint", { hasText: "State of charge, 0 to 100." })).toBeVisible();
  });

  test("a custom Live Activity's form does too", async ({ page, panel }) => {
    const card = page.locator("aivi-activity-card", { hasText: "Car charging" });
    await panel.open(card);
    await panel.edit(card);
    await expect(page).toHaveURL(/\/aivi\/activity\/ev-charge$/);
    await expect(page.locator('.field[data-key="battery_level"] .fhint')).toContainText(
      "State of charge, 0 to 100.",
    );
    await expect(page.locator('.field[data-key="charge_state"] .fhint')).toContainText(
      "complete (reached the limit, still plugged in)",
    );
  });
});
