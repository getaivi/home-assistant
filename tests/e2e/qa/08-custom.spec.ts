import type { Locator, Page } from "@playwright/test";
import { addRow, pickEntity } from "../panel";
import { expect, test } from "./fixtures";

/** The content of a custom template's push, as far as these journeys
 * read it. */
interface Values {
  cars?: { name?: string; battery_level?: number; charge_state?: string; range?: number }[];
  parcels?: { tracking_number?: string; status?: string }[];
}

function values(push: { content?: unknown }): Values {
  return (push.content ?? {}) as Values;
}

/** Feed a property's row from an entity, through its source menu. */
async function fromEntity(page: Page, row: Locator, query: string, id: string): Promise<void> {
  await row.locator(":scope > .fsrc select").selectOption("entity");
  await pickEntity(page, row.locator(":scope > .fmain .cbx input").first(), query, id);
}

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

  // The car is many entities: each car is set up item by item, its
  // properties fed from their own helpers or typed in.
  test("Model 3 is set up car by car and pushes both cars", async ({ mock, page, panel }) => {
    const card = page.locator(".wcard", { hasText: "Model 3" });
    await panel.open(card);
    await panel.edit(card);
    const cars = page.locator('.field[data-key="cars"]');
    await expect(cars.locator(":scope > .fsrc select")).toHaveValue("items");

    const car = (i: number, name: string): Locator =>
      page.locator(`.field[data-key="cars.${i}.${name}"]`);
    await expect(page.locator('.field[data-key="cars.0"] .flabel').first()).toHaveText("Car 1");
    await car(0, "name").locator("input[type=text]").first().fill("Model 3");
    await fromEntity(page, car(0, "battery_level"), "car battery", "input_number.car_battery");
    await fromEntity(
      page,
      car(0, "charge_state"),
      "car charge state",
      "input_select.car_charge_state",
    );

    await cars.locator(".additem").click();
    await expect(page.locator('.field[data-key="cars.1"] .flabel').first()).toHaveText("Car 2");
    await car(1, "name").locator("input[type=text]").first().fill("Ioniq 5");
    await fromEntity(
      page,
      car(1, "battery_level"),
      "second car battery",
      "input_number.car2_battery",
    );
    await fromEntity(
      page,
      car(1, "charge_state"),
      "second car charge",
      "input_select.car2_charge_state",
    );
    await fromEntity(page, car(1, "range"), "second car range", "input_number.car2_range");

    await panel.saveAndLeave();
    await expect
      .poll(
        async () => {
          const push = await mock.findPush((p) => p.slug === "ev");
          return push ? values(push).cars : undefined;
        },
        { message: "the mock receives both cars", timeout: 30_000 },
      )
      .toEqual([
        { name: "Model 3", battery_level: 64, charge_state: "charging" },
        { name: "Ioniq 5", battery_level: 88, charge_state: "plugged", range: 410 },
      ]);
  });

  // A list that follows whatever entities there are: one entity per
  // parcel, each item reading its entity.
  test("Parcels is built with one entity per item", async ({ mock, page, panel }) => {
    const card = page.locator(".wcard", { hasText: "Parcels" });
    await panel.open(card);
    await panel.edit(card);
    const parcels = page.locator('.field[data-key="parcels"]');
    await expect(parcels.locator(":scope > .fsrc select")).toHaveValue("entities");

    await addRow(page, "input_boolean.car_locked", '.field[data-key="parcels"]');
    await parcels.locator('.readrow[data-read="tracking_number"] select').selectOption("entity_id");
    const status = parcels.locator('.readrow[data-read="status"]');
    await status.locator("select").first().selectOption("fixed");
    await status.locator("select").nth(1).selectOption("in_transit");

    await panel.saveAndLeave();
    await expect
      .poll(
        async () => {
          const push = await mock.findPush((p) => p.slug === "parcels");
          return push ? values(push).parcels : undefined;
        },
        { message: "the mock receives the parcel", timeout: 30_000 },
      )
      .toEqual([{ tracking_number: "input_boolean.car_locked", status: "in_transit" }]);
  });
});
