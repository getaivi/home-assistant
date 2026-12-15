// Custom templates: the hub card names the template and version (or why
// it can't be set up), and the editor builds its form from the version
// the widget draws, read when it opens, and saves that version along.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { AiviPanel } from "../src/aivi-panel";
import type { HassLike } from "../src/types/hass";
import { $, $$, makeHass, mountPanel, sr, text, tick, until } from "./harness";

afterEach(() => {
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

const RECORD = {
  template_id: "tpl_1",
  version_id: "ver_1",
  name: "Plant",
  number: "1.0",
  inputs: {},
  actions: {},
};

const TEMPLATE = {
  slug: "custom",
  fields: [
    {
      key: "moisture",
      required: true,
      kind: "number_literal",
      hint: "Soil moisture, in percent",
      input: { type: "integer", nullable: false, unit: "%" },
      slots: { "": { bare: "literal", sources: ["entity", "attribute", "template"] } },
    },
    { key: "tap_url", advanced: true, kind: "url" },
  ],
};

interface Calls {
  sent: Record<string, unknown>[];
}

/** The mock account lists a custom "plant" widget; `custom` is what
 * aivi/custom_template answers (a rejection for an error). */
function customHass(custom: () => Promise<unknown>, info: object = RECORD): HassLike & Calls {
  const hass = makeHass() as HassLike & Calls;
  hass.sent = [];
  const orig = hass.callWS.bind(hass);
  hass.callWS = async (msg: object): Promise<unknown> => {
    const m = msg as Record<string, unknown>;
    hass.sent.push(m);
    if (m["type"] === "aivi/widgets") {
      const res = (await orig(msg)) as { widgets: object[] };
      const readable = !("reason" in info);
      return {
        widgets: [
          ...res.widgets,
          { slug: "plant", name: "Plant", template: "custom", supported: readable, custom: info },
        ],
      };
    }
    if (m["type"] === "aivi/custom_template") return custom();
    if (m["type"] === "aivi/preview" && m["template"] === "custom")
      return { content: { moisture: (m["bindings"] as Record<string, unknown>)["moisture"] } };
    if (m["type"] === "aivi/save" && m["template"] === "custom")
      return { subentry_id: "sub_plant" };
    return orig(msg);
  };
  return hass;
}

function plantCard(panel: AiviPanel): HTMLElement {
  const card = $$(sr(panel), "aivi-widget-card").find((c) => text($(c, ".nm")) === "Plant");
  if (!card) throw new Error("no plant card");
  return card;
}

function openPlant(panel: AiviPanel): void {
  const acc = panel.accounts[0];
  if (!acc) throw new Error("no mock account");
  const remote = (panel.aiviWidgets[acc.entry_id] ?? []).find((w) => w.slug === "plant") ?? null;
  panel.openEditor(acc, remote, null);
}

describe("the hub card", () => {
  it("names the template and its version", async () => {
    const panel = await mountPanel(customHass(() => Promise.resolve({})));
    await until(() => $$(sr(panel), "aivi-widget-card").length > 3, "cards");
    expect(text($(plantCard(panel), ".chip"))).toBe("Plant v1.0");
  });

  it("names the version alone when Aivi names no template", async () => {
    const panel = await mountPanel(customHass(() => Promise.resolve({}), { ...RECORD, name: "" }));
    await until(() => $$(sr(panel), "aivi-widget-card").length > 3, "cards");
    expect(text($(plantCard(panel), ".chip"))).toBe("Custom v1.0");
  });

  it("says why a version can't be set up", async () => {
    const panel = await mountPanel(customHass(() => Promise.resolve({}), { reason: "not_custom" }));
    await until(() => $$(sr(panel), "aivi-widget-card").length > 3, "cards");
    expect(text($(plantCard(panel), ".sum"))).toContain("no longer draws a custom template");
    expect(text($(plantCard(panel), ".chip"))).toBe("Custom");
  });
});

describe("the editor", () => {
  it("builds the form from the version and saves it along", async () => {
    const hass = customHass(() =>
      Promise.resolve({ template: TEMPLATE, custom: RECORD, offline: false }),
    );
    const panel = await mountPanel(hass);
    openPlant(panel);
    await until(() => !!sr(panel).querySelector("aivi-editor .form"), "custom form");
    const root = sr(panel);

    expect(text($(root, ".edname .subtitle"))).toContain("Plant v1.0");
    expect(text($(root, '.field[data-key="moisture"] .fhint'))).toBe("Soil moisture, in percent");
    // Suggest knows only the built-in templates.
    expect(root.querySelector(".aibtn")).toBeNull();
    expect(root.querySelector(".formcol .notice")).toBeNull();

    const editor = panel.editorState;
    if (!editor) throw new Error("no editor");
    editor.bindings["moisture"] = 40;
    ($(root, "aivi-editor") as unknown as { updateValidation(): void }).updateValidation();
    await tick();
    $(root, ".topbar .btn.primary").click();
    await until(() => hass.sent.some((m) => m["type"] === "aivi/save"), "save");
    const save = hass.sent.find((m) => m["type"] === "aivi/save");
    expect(save?.["custom"]).toEqual(RECORD);
    expect(save?.["template"]).toBe("custom");
    const preview = hass.sent.find((m) => m["type"] === "aivi/preview");
    expect(preview?.["custom"]).toEqual(RECORD);
  });

  it("warns when it shows the saved version while Aivi is unreachable", async () => {
    const panel = await mountPanel(
      customHass(() => Promise.resolve({ template: TEMPLATE, custom: RECORD, offline: true })),
    );
    openPlant(panel);
    await until(() => !!sr(panel).querySelector("aivi-editor .form"), "custom form");
    expect(text($(sr(panel), ".formcol"))).toContain("Aivi is unreachable");
  });

  it("says why the version can't be read", async () => {
    const panel = await mountPanel(
      customHass(() => Promise.reject({ code: "not_custom", message: "gone" })),
    );
    openPlant(panel);
    await until(() => !!sr(panel).querySelector("aivi-editor .hero-empty h2"), "error card");
    expect(text($(sr(panel), "aivi-editor .hero-empty"))).toContain(
      "no longer draws a custom template",
    );
  });
});
