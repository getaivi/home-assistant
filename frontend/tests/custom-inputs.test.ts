// A custom template's object and array inputs in the editor: an object
// fed property by property, a list item by item, one value as the escape hatch, and what the preview says
// it leaves out.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { AiviPanel } from "../src/aivi-panel";
import { removeItem } from "../src/custom-inputs";
import { inputBound, inputMode, itemField, seedModes } from "../src/input-modes";
import type { Bindings } from "../src/types/bindings";
import type { HassLike } from "../src/types/hass";
import type { FieldMeta } from "../src/types/meta";
import {
  $,
  fieldRow,
  makeHass,
  mountPanel,
  setInput,
  setSelect,
  sourceMenu,
  sr,
  text,
  tick,
  until,
} from "./harness";

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

const RECORD = {
  template_id: "tpl_1",
  version_id: "ver_1",
  name: "Trip",
  number: "1.0",
  inputs: {},
  actions: {},
};

const TEXT_SLOT = {
  "": { kind: "text", bare: "literal", sources: ["entity", "attribute", "template"] },
} as const satisfies FieldMeta["slots"];
const WHOLE_SLOT = {
  "": { kind: "text", bare: "literal", sources: ["attribute", "template"] },
} as const satisfies FieldMeta["slots"];

const TRIP: FieldMeta = {
  key: "trip",
  label: "Trip",
  required: true,
  kind: "object",
  input: { type: "object", nullable: false },
  slots: WHOLE_SLOT,
  modes: ["properties", "value"],
  properties: [
    {
      key: "trip.from",
      label: "From",
      required: true,
      kind: "text",
      input: { type: "string", nullable: false },
      slots: TEXT_SLOT,
    },
    {
      key: "trip.via",
      label: "Via",
      kind: "text",
      input: { type: "string", nullable: false },
      slots: TEXT_SLOT,
    },
  ],
} as FieldMeta;

/** A list of numbers: each item one number, from its own source. */
const TEMPS: FieldMeta = {
  key: "temps",
  label: "Temperatures",
  kind: "array",
  input: { type: "array", nullable: false },
  slots: WHOLE_SLOT,
  modes: ["items", "value"],
  element: {
    key: "temps.*",
    label: "Temperature",
    kind: "number_literal",
    input: { type: "number", nullable: false },
    slots: TEXT_SLOT,
  },
} as FieldMeta;

/** Up to two cars, each set up item by item: a typed name, a battery
 * level from its own sensor. */
const CAR: FieldMeta = {
  key: "cars.*",
  label: "Car",
  kind: "object",
  input: { type: "object", nullable: false },
  slots: WHOLE_SLOT,
  modes: ["properties", "value"],
  properties: [
    {
      key: "cars.*.name",
      label: "Name",
      required: true,
      kind: "text",
      hint: "What the person calls the car.",
      input: { type: "string", nullable: false },
      slots: TEXT_SLOT,
    },
    {
      key: "cars.*.battery_level",
      label: "Battery level",
      required: true,
      kind: "number_literal",
      input: { type: "number", nullable: false },
      slots: TEXT_SLOT,
    },
  ],
} as FieldMeta;

const CARS: FieldMeta = {
  key: "cars",
  label: "Cars",
  required: true,
  kind: "array",
  input: { type: "array", nullable: false, max_items: 2 },
  slots: WHOLE_SLOT,
  modes: ["items", "value"],
  element: CAR,
} as FieldMeta;

const TEMPLATE = { slug: "custom", fields: [TRIP, TEMPS, CARS] };

interface Calls {
  sent: Record<string, unknown>[];
}

/** A custom "plant" widget whose version has the three inputs; previews
 * answer `problems`. */
function tripHass(problems: object[] = []): HassLike & Calls {
  const hass = makeHass() as HassLike & Calls;
  hass.sent = [];
  const orig = hass.callWS.bind(hass);
  hass.callWS = async (msg: object): Promise<unknown> => {
    const m = msg as Record<string, unknown>;
    hass.sent.push(m);
    if (m["type"] === "aivi/widgets") {
      const res = (await orig(msg)) as { widgets: object[] };
      return {
        widgets: [
          ...res.widgets,
          { slug: "trip", name: "Trip", template: "custom", supported: true, custom: RECORD },
        ],
      };
    }
    if (m["type"] === "aivi/custom_template")
      return { template: TEMPLATE, custom: RECORD, offline: false };
    if (m["type"] === "aivi/preview" && m["template"] === "custom")
      return { content: null, problems };
    return orig(msg);
  };
  return hass;
}

async function openTrip(hass: HassLike): Promise<{ panel: AiviPanel; root: ShadowRoot }> {
  const panel = await mountPanel(hass);
  const acc = panel.accounts[0];
  if (!acc) throw new Error("no mock account");
  const remote = (panel.aiviWidgets[acc.entry_id] ?? []).find((w) => w.slug === "trip") ?? null;
  panel.openEditor(acc, remote, null);
  await until(() => !!sr(panel).querySelector('aivi-field-row[data-key="trip.from"]'), "form");
  return { panel, root: sr(panel) };
}

function bindings(panel: AiviPanel): Bindings {
  const state = panel.editorState;
  if (!state) throw new Error("no editor");
  return state.bindings;
}

describe("how an input is fed", () => {
  it("starts an empty object by property and an empty list item by item", () => {
    const b: Bindings = { temps: "[1]" };
    seedModes([TRIP, TEMPS], b);
    // A list that holds a value keeps it.
    expect(b).toEqual({ trip__mode: "properties", temps: "[1]" });
    const empty: Bindings = {};
    seedModes([TEMPS], empty);
    expect(empty).toEqual({ temps__mode: "items", temps__count: 1 });
  });

  it("starts a short list with the items it needs, each by property", () => {
    const b: Bindings = {};
    seedModes([CARS], b);
    expect(b).toEqual({ cars__mode: "items", cars__count: 1, "cars.0__mode": "properties" });
    const car = itemField(CARS, 1);
    expect(car?.key).toBe("cars.1");
    expect(car?.label).toBe("Car 2");
    // Only the first car is needed: the list is required.
    expect(car?.required).toBe(false);
    expect(itemField(CARS, 0)?.required).toBe(true);
    expect(car?.properties?.map((p) => p.key)).toEqual(["cars.1.name", "cars.1.battery_level"]);
  });

  it("moves later items up when one is removed", () => {
    const b: Bindings = {
      cars__mode: "items",
      cars__count: 3,
      "cars.0.name": "A",
      "cars.1.name": "B",
      "cars.1.battery_level__entity": "sensor.b",
      "cars.2__mode": "properties",
      "cars.2.name": "C",
      "cars.10": "untouched",
      carsx: "other",
    };
    removeItem(b, "cars", 1, 3);
    expect(b).toEqual({
      cars__mode: "items",
      cars__count: 2,
      "cars.0.name": "A",
      "cars.1__mode": "properties",
      "cars.1.name": "C",
      "cars.9": "untouched",
      carsx: "other",
    });
  });

  it("reads a way it doesn't offer as one value", () => {
    expect(inputMode(TRIP, { trip__mode: "entities" })).toBe("value");
    // A list stored with a way no longer offered reads as one value too.
    expect(inputMode(CARS, { cars__mode: "entities" })).toBe("value");
    expect(inputMode(TRIP, { trip__mode: "properties" })).toBe("properties");
  });

  it("is bound by its properties, its items, or its value", () => {
    expect(inputBound(TRIP, { trip__mode: "properties" })).toBe(false);
    expect(inputBound(TRIP, { trip__mode: "properties", "trip.via": "x" })).toBe(false);
    expect(inputBound(TRIP, { trip__mode: "properties", "trip.from__entity": "sensor.a" })).toBe(
      true,
    );
    expect(inputBound(TEMPS, { temps__mode: "items", temps__count: 2 })).toBe(false);
    expect(inputBound(TEMPS, { temps__mode: "items", temps__count: 2, "temps.1": "3" })).toBe(true);
    expect(inputBound(TRIP, { trip: "{}" })).toBeNull();
    const cars = { cars__mode: "items", cars__count: 1, "cars.0__mode": "properties" };
    expect(inputBound(CARS, cars)).toBe(false);
    expect(inputBound(CARS, { ...cars, "cars.0.name": "Model 3" })).toBe(false);
    expect(
      inputBound(CARS, {
        ...cars,
        "cars.0.name": "Model 3",
        "cars.0.battery_level__entity": "sensor.car_battery",
      }),
    ).toBe(true);
  });
});

describe("the editor", () => {
  it("shows an object's properties as rows of their own", async () => {
    const { panel, root } = await openTrip(tripHass());
    const trip = fieldRow(root, "trip");

    expect(bindings(panel)["trip__mode"]).toBe("properties");
    expect(text($(trip, ".flabel"))).toContain("Trip");
    expect(sourceMenu(trip).value).toBe("properties");
    const from = fieldRow(trip, "trip.from");
    expect(text($(from, ".flabel"))).toContain("From");
    // The form opened with the way it starts: not a change.
    const editor = $(root, "aivi-editor") as unknown as { isDirty(): boolean };
    expect(editor.isDirty()).toBe(false);

    setInput($(from, "input[type=text]"), "Home");
    expect(bindings(panel)["trip.from"]).toBe("Home");
    expect(editor.isDirty()).toBe(true);
  });

  it("switches an object to one value and back without losing either", async () => {
    const { panel, root } = await openTrip(tripHass());
    setInput($(fieldRow(root, "trip.from"), "input[type=text]"), "Home");

    setSelect(sourceMenu(fieldRow(root, "trip")), "template");
    await tick();
    const b = bindings(panel);
    expect(b["trip__mode"]).toBeUndefined();
    expect(b["trip.from"]).toBeUndefined();
    expect(b["trip__template"]).toBe("");
    expect(root.querySelector('aivi-field-row[data-key="trip.from"]')).toBeNull();
    expect(text(fieldRow(root, "trip"))).toContain("One JSON object");

    setSelect(sourceMenu(fieldRow(root, "trip")), "properties");
    await tick();
    expect(b["trip__mode"]).toBe("properties");
    expect(b["trip.from"]).toBe("Home");
    expect(b["trip__template"]).toBeUndefined();
  });

  it("sets up a short list item by item", async () => {
    const { panel, root } = await openTrip(tripHass());
    const row = fieldRow(root, "cars");
    const b = bindings(panel);
    expect(sourceMenu(row).value).toBe("items");
    const menu = [...(sourceMenu(row) as HTMLSelectElement).options].map((o) => o.text);
    // Item by item, then the usual sources of the whole list.
    expect(menu).toEqual(["Item by item", "Fixed value", "Attribute", "Template"]);

    // Car 1 is there to fill in, with each property's own description.
    const first = fieldRow(row, "cars.0");
    expect(text($(first, ".flabel"))).toBe("Car 1");
    expect(text(fieldRow(first, "cars.0.name"))).toContain("What the person calls the car.");
    setInput($(fieldRow(first, "cars.0.name"), "input[type=text]"), "Model 3");
    expect(b["cars.0.name"]).toBe("Model 3");
    // The list needs a car: the only one can't be removed.
    expect(first.querySelector(".itemrm")).toBeNull();

    // A second car, up to the limit.
    $(row, ".additem").click();
    await tick();
    expect(b["cars__count"]).toBe(2);
    expect(b["cars.1__mode"]).toBe("properties");
    const second = fieldRow(row, "cars.1");
    expect(text($(second, ".flabel"))).toBe("Car 2");
    setInput($(fieldRow(second, "cars.1.name"), "input[type=text]"), "Ioniq");
    expect(row.querySelector(".additem")).toBeNull();
    expect(text($(row, ".count"))).toBe("2 of 2");

    // Removing the first moves the second up.
    $(fieldRow(row, "cars.0"), ".itemrm").click();
    await tick();
    expect(b["cars__count"]).toBe(1);
    expect(b["cars.0.name"]).toBe("Ioniq");
    expect(b["cars.1.name"]).toBeUndefined();
    expect(text($(fieldRow(row, "cars.0"), ".flabel"))).toBe("Car 1");
  });

  it("sets up a list of numbers one number per item", async () => {
    const { panel, root } = await openTrip(tripHass());
    const row = fieldRow(root, "temps");
    expect(sourceMenu(row).value).toBe("items");
    const first = fieldRow(row, "temps.0");
    expect(text($(first, ".flabel"))).toBe("Temperature 1");
    setInput($(first, "input[type=text]"), "21.5");
    const b = bindings(panel);
    expect(b["temps.0"]).toBe(21.5);
    // Each number has its own sources.
    setSelect(sourceMenu(first), "entity");
    await tick();
    expect(b["temps.0__entity"]).toBeDefined();
    $(row, ".additem").click();
    await tick();
    expect(text($(fieldRow(row, "temps.1"), ".flabel"))).toBe("Temperature 2");
    expect(text($(row, ".additem"))).toBe("Add temperature");
  });

  it("says under each row what the preview leaves out", async () => {
    const { root } = await openTrip(
      tripHass([
        {
          pointer: "/cars/0",
          address: "cars.0",
          message: "Item 1 is left out: it has no value.",
        },
        { pointer: "/trip/from", address: "trip.from", message: "It has no value right now." },
      ]),
    );
    await until(() => !!root.querySelector(".vproblems"), "problems");
    expect(text($(fieldRow(root, "cars.0"), ".vproblems"))).toContain("Item 1 is left out");
    expect(text($(fieldRow(root, "trip.from"), ".vproblems"))).toContain("no value right now");
    expect(fieldRow(root, "trip").querySelector(":scope > .fmain > .vproblems")).toBeNull();
  });

  it("names a custom template's own staleness hint", async () => {
    const { root } = await openTrip(tripHass());
    expect(text($(root, ".field.delivery .fhint"))).toContain(
      "the template shows them as outdated",
    );
  });
});
