// A custom template's object and array inputs in the editor: an object
// fed property by property, a list built from entities with what each
// item reads, one value as the escape hatch, and what the preview says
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
  $$,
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

const DEPARTURES: FieldMeta = {
  key: "departures",
  label: "Departures",
  kind: "array",
  input: { type: "array", nullable: false, max_items: 2 },
  slots: WHOLE_SLOT,
  modes: ["entities", "value"],
  item: {
    kind: "object",
    input: { type: "object", nullable: false },
    properties: [
      {
        name: "line",
        label: "Line",
        required: true,
        kind: "text",
        input: { type: "string", nullable: false },
      },
      {
        name: "kind",
        label: "Kind",
        required: false,
        kind: "enum",
        options: ["bus", "tram"],
        input: { type: "string", nullable: false },
      },
    ],
  },
} as FieldMeta;

const TEMPS: FieldMeta = {
  key: "temps",
  label: "Temperatures",
  kind: "array",
  input: { type: "array", nullable: false },
  slots: WHOLE_SLOT,
  modes: ["entities", "value"],
  item: { kind: "number_literal", input: { type: "number", nullable: false } },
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
  modes: ["items", "entities", "value"],
  element: CAR,
  item: { kind: "object", input: { type: "object", nullable: false }, properties: [] },
} as FieldMeta;

const TEMPLATE = { slug: "custom", fields: [TRIP, DEPARTURES, TEMPS, CARS] };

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
  it("starts an empty object by property and a list of objects from entities", () => {
    const b: Bindings = { temps: "[1]" };
    seedModes([TRIP, DEPARTURES, TEMPS], b);
    expect(b).toEqual({ trip__mode: "properties", departures__mode: "entities", temps: "[1]" });
    // A list of plain values keeps one value until picked.
    const empty: Bindings = {};
    seedModes([TEMPS], empty);
    expect(empty).toEqual({});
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
    expect(inputMode(TRIP, { trip__mode: "properties" })).toBe("properties");
  });

  it("is bound by its properties, its entities, or its value", () => {
    expect(inputBound(TRIP, { trip__mode: "properties" })).toBe(false);
    expect(inputBound(TRIP, { trip__mode: "properties", "trip.via": "x" })).toBe(false);
    expect(inputBound(TRIP, { trip__mode: "properties", "trip.from__entity": "sensor.a" })).toBe(
      true,
    );
    expect(inputBound(DEPARTURES, { departures__mode: "entities" })).toBe(false);
    expect(
      inputBound(DEPARTURES, { departures__mode: "entities", departures__entities: ["sensor.a"] }),
    ).toBe(true);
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

  it("builds a list from entities and what each item reads", async () => {
    const hass = tripHass();
    const { panel, root } = await openTrip(hass);
    const row = fieldRow(root, "departures");
    const editor = $(root, "aivi-editor") as unknown as {
      editorState: { bindings: Bindings };
      requestUpdate(): void;
    };

    // Entities are added through the picker.
    const picker = $(row, "aivi-entity-combobox") as unknown as {
      onSelect(id: string | null): void;
    };
    picker.onSelect("sensor.living_temp");
    await tick();
    picker.onSelect("sensor.outdoor_temp");
    await tick();
    const b = bindings(panel);
    expect(b["departures__entities"]).toEqual(["sensor.living_temp", "sensor.outdoor_temp"]);
    // Full at the template's limit: no picker, a count.
    expect(row.querySelector("aivi-entity-combobox")).toBeNull();
    expect(text($(row, ".count"))).toBe("2 of 2");

    // Reordered and removed.
    $$(row, ".ordrow")[1]?.querySelector<HTMLButtonElement>(".mv")?.click();
    await tick();
    expect(b["departures__entities"]).toEqual(["sensor.outdoor_temp", "sensor.living_temp"]);
    $$(row, ".ordrow")[0]?.querySelector<HTMLButtonElement>(".rm")?.click();
    await tick();
    expect(b["departures__entities"]).toEqual(["sensor.living_temp"]);

    // Line reads an attribute the entities have; kind is fixed.
    const line = $(row, '.readrow[data-read="line"]');
    setSelect($(line, "select"), "attribute");
    await tick();
    const attrs = $$(line, "select")[1] as HTMLSelectElement;
    expect([...attrs.options].map((o) => o.value)).toContain("friendly_name");
    setSelect(attrs, "friendly_name");
    await tick();
    const kind = $(row, '.readrow[data-read="kind"]');
    setSelect($(kind, "select"), "fixed");
    await tick();
    setSelect($$(kind, "select")[1] as HTMLElement, "tram");
    await tick();
    expect(b["departures__read"]).toEqual({
      line: { source: "attribute", attribute: "friendly_name" },
      kind: { source: "fixed", value: "tram" },
    });
    expect(text($(line, ".freq"))).not.toContain("required");

    // Back to nothing for an optional property.
    setSelect($(kind, "select"), "");
    await tick();
    expect(b["departures__read"]).toEqual({
      line: { source: "attribute", attribute: "friendly_name" },
    });
    editor.requestUpdate();
  });

  it("reads each item's state for a list of plain values", async () => {
    const { panel, root } = await openTrip(tripHass());
    const row = fieldRow(root, "temps");
    expect(sourceMenu(row).value).toBe("literal");

    setSelect(sourceMenu(row), "entities");
    await tick();
    const b = bindings(panel);
    expect(b["temps__mode"]).toBe("entities");
    const read = $(row, '.readrow[data-read=""] select') as HTMLSelectElement;
    expect(read.value).toBe("state");
    const fixed = [...read.options].map((o) => o.value);
    expect(fixed).not.toContain("name");

    setSelect(read, "fixed");
    await tick();
    setInput($(row, '.readrow[data-read=""] input'), "21.5");
    expect(b["temps__read"]).toEqual({ "": { source: "fixed", value: 21.5 } });
  });

  it("sets up a short list item by item", async () => {
    const { panel, root } = await openTrip(tripHass());
    const row = fieldRow(root, "cars");
    const b = bindings(panel);
    expect(sourceMenu(row).value).toBe("items");
    const menu = [...(sourceMenu(row) as HTMLSelectElement).options].map((o) => o.text);
    expect(menu.slice(0, 2)).toEqual(["Item by item", "One entity per item (reads attributes)"]);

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

  it("keeps one entity per item on offer for a short list", async () => {
    const { panel, root } = await openTrip(tripHass());
    setSelect(sourceMenu(fieldRow(root, "cars")), "entities");
    await tick();
    const b = bindings(panel);
    expect(b["cars__mode"]).toBe("entities");
    expect(b["cars__count"]).toBeUndefined();
    expect(fieldRow(root, "cars").querySelector("aivi-entity-combobox")).not.toBeNull();

    setSelect(sourceMenu(fieldRow(root, "cars")), "items");
    await tick();
    expect(b["cars__count"]).toBe(1);
    expect(fieldRow(root, "cars.0")).toBeTruthy();
  });

  it("says under each row what the preview leaves out", async () => {
    const { root } = await openTrip(
      tripHass([
        {
          pointer: "/departures/0",
          address: "departures",
          message: "sensor.gone is left out: line reads nothing it can use.",
        },
        { pointer: "/trip/from", address: "trip.from", message: "It has no value right now." },
      ]),
    );
    await until(() => !!root.querySelector(".vproblems"), "problems");
    expect(text($(fieldRow(root, "departures"), ".vproblems"))).toContain(
      "sensor.gone is left out",
    );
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
