import type { Locator, Page } from "@playwright/test";
import { pickEntity } from "../panel";
import { expect, test } from "./fixtures";

/** The content of a custom template's push, as far as these journeys
 * read it. */
interface Values {
  cars?: { name?: string; battery_level?: number; charge_state?: string; range?: number }[];
  parcels?: { tracking_number?: string; status?: string; label?: string }[];
  stops?: {
    name: string;
    departures: { line: string; direction: string; planned_at: string }[];
  }[];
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

    await cars.locator(":scope > .fmain > .rowfoot .additem").click();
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

  // Every list is item by item: Parcel 1 and Parcel 2, each from its own
  // helpers.
  test("Parcels is set up parcel by parcel", async ({ mock, page, panel }) => {
    const card = page.locator(".wcard", { hasText: "Parcels" });
    await panel.open(card);
    await panel.edit(card);
    const parcels = page.locator('.field[data-key="parcels"]');
    await expect(parcels.locator(":scope > .fsrc select")).toHaveValue("items");
    const parcel = (i: number, name: string): Locator =>
      page.locator(`.field[data-key="parcels.${i}.${name}"]`);

    await expect(page.locator('.field[data-key="parcels.0"] .flabel').first()).toHaveText(
      "Parcel 1",
    );
    await fromEntity(
      page,
      parcel(0, "tracking_number"),
      "parcel tracking",
      "input_text.parcel_tracking",
    );
    await fromEntity(page, parcel(0, "status"), "parcel status", "input_select.parcel_status");
    await parcels.locator(":scope > .fmain > .rowfoot .additem").click();
    await expect(page.locator('.field[data-key="parcels.1"] .flabel').first()).toHaveText(
      "Parcel 2",
    );
    await fromEntity(
      page,
      parcel(1, "tracking_number"),
      "second parcel tracking",
      "input_text.parcel2_tracking",
    );
    await fromEntity(
      page,
      parcel(1, "status"),
      "second parcel status",
      "input_select.parcel2_status",
    );
    await parcel(1, "label").locator("input[type=text]").first().fill("Running shoes");

    await panel.saveAndLeave();
    await expect
      .poll(
        async () => {
          const push = await mock.findPush((p) => p.slug === "parcels");
          return push ? values(push).parcels : undefined;
        },
        { message: "the mock receives both parcels", timeout: 30_000 },
      )
      .toEqual([
        { tracking_number: "JD014600006281234567", status: "out_for_delivery" },
        { tracking_number: "1Z999AA10123456784", status: "in_transit", label: "Running shoes" },
      ]);
  });

  // A list in a list's item: Stop 1 has departures of its own, added
  // inside it, and the push carries them at their depth.
  test("Commute sets up a stop's departures inside it", async ({ mock, page, panel }) => {
    const card = page.locator(".wcard", { hasText: "Commute" });
    await panel.open(card);
    await panel.edit(card);
    const field = (key: string): Locator => page.locator(`.field[data-key="${key}"]`);
    await expect(field("stops.0").locator(".flabel").first()).toHaveText("Stop 1");
    await expect(field("stops.0.departures.0").locator(".flabel").first()).toHaveText(
      "Departure 1",
    );

    await field("stops.0.name").locator("input[type=text]").first().fill("Odenplan");
    const first = "stops.0.departures.0";
    await field(`${first}.line`).locator("input[type=text]").first().fill("4");
    await field(`${first}.direction`).locator("input[type=text]").first().fill("Radiohuset");
    await fromEntity(page, field(`${first}.planned_at`), "next bus", "sensor.next_bus");
    // A second departure, added inside the stop.
    await field("stops.0.departures").locator(":scope > .fmain > .rowfoot .additem").click();
    const second = "stops.0.departures.1";
    await expect(field(second).locator(".flabel").first()).toHaveText("Departure 2");
    await field(`${second}.line`).locator("input[type=text]").first().fill("40");
    await field(`${second}.direction`).locator("input[type=text]").first().fill("Uppsala C");
    await field(`${second}.planned_at`)
      .locator("input[type=text]")
      .first()
      .fill("2026-12-17T09:00:00+01:00");

    await panel.saveAndLeave();
    await expect
      .poll(
        async () => {
          const push = await mock.findPush((p) => p.slug === "commute");
          const stops = push ? (push.content as Values).stops : undefined;
          return stops?.map((stop) => ({
            name: stop.name,
            lines: stop.departures.map((d) => [d.line, d.direction]),
            timed: stop.departures.every((d) => !Number.isNaN(Date.parse(d.planned_at))),
          }));
        },
        { message: "the mock receives the stop with both departures", timeout: 30_000 },
      )
      .toEqual([
        {
          name: "Odenplan",
          lines: [
            ["4", "Radiohuset"],
            ["40", "Uppsala C"],
          ],
          timed: true,
        },
      ]);
  });
});
