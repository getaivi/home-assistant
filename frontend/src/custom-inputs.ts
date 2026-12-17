// A custom template's object and array inputs. Each can be fed two
// ways, picked in the row's one source menu beside the slot's own
// sources:
//
// - an object **by property**: every property is a field row of its own
//   (an `aivi-field-row` at the property's address, `trip.from`), with its
//   own fixed value or source, nested as deep as the template goes;
// - an array **item by item**: a few items (Car 1, Car 2), each a row of
//   its own at `<address>.<index>` (`cars.0`), fed every way an input
//   is: an object item by property, each property from its own entity,
//   attribute, template or fixed value;
// - as **one value**: JSON typed here, or an attribute or a template that
//   gives the whole object or list (the escape hatch).
//
// How it is fed is stored as `<address>__mode`; a list's number of
// items as `<address>__count`
// (custom_components/aivi/custom/nested.py reads them). What a field
// held under one way is remembered for the session when another is
// picked, as a slot's sources are (value-source.ts).

import { html, nothing, type TemplateResult } from "lit";
import { keyed } from "lit/directives/keyed.js";
import type { AiviFieldRow } from "./aivi-field-row";
import { sources } from "./const";
import { sourceable, sourceMenu } from "./field-source";
import { t } from "./i18n";
import {
  fewestItems,
  inputKey,
  inputMode,
  itemCount,
  itemField,
  seedItems,
  seedModes,
} from "./input-modes";
import { note } from "./notice";
import type { Bindings } from "./types/bindings";
import type { ValueProblem } from "./types/content";
import type { FieldMeta, InputMode } from "./types/meta";
import { markerKeys, type SlotMode, setSlotMode, slotMode, swapSource } from "./value-source";

/** The keys a way of feeding holds, to remember when another is
 * picked. */
function modeKeys(b: Bindings, addr: string, mode: InputMode): string[] {
  if (mode === "value") return [addr, ...markerKeys(addr)];
  return [
    inputKey(addr, "mode"),
    ...(mode === "items" ? [inputKey(addr, "count")] : []),
    ...Object.keys(b).filter((key) => key.startsWith(`${addr}.`)),
  ];
}

/** Switch how an input is fed: to a structural way (`next` "properties"
 * or "items"), or to one value with the slot's mode `slot`. */
function switchMode(
  row: AiviFieldRow,
  field: FieldMeta,
  next: InputMode,
  slot: SlotMode = "literal",
): void {
  const b = row.bindings;
  const addr = field.key;
  const current = inputMode(field, b);
  if (current !== next)
    swapSource(
      b,
      addr,
      { name: `way-${current}`, keys: modeKeys(b, addr, current) },
      `way-${next}`,
    );
  if (next === "value") setSlotMode(b, addr, slot);
  else {
    b[inputKey(addr, "mode")] = next;
    if (next === "properties") seedModes(field.properties ?? [], b);
    if (next === "items" && !itemCount(field, b))
      seedItems(field, b, Math.max(1, fewestItems(field)));
  }
  row.requestUpdate();
  row.editor.schedulePreview();
  row.editor.updateValidation();
}

/** The control of an object or array input: its source menu at the row's
 * trailing edge, with the structural way first, and the body of the way
 * it is fed. `literal` is the JSON text control of one value. */
export function inputControl(
  row: AiviFieldRow,
  field: FieldMeta,
  label: string,
  literal: () => unknown,
): unknown {
  const b = row.bindings;
  const mode = inputMode(field, b);
  const slot = field.slots?.[""];
  let body: unknown;
  if (mode === "properties") body = propertiesBody(row, field, label);
  else if (mode === "items") body = itemsBody(row, field, label);
  else {
    const hint = t(
      field.kind === "array" ? "custom-input.value-hint-array" : "custom-input.value-hint-object",
    );
    body = html`${slot ? sourceable(row, field.key, slot, label, literal) : literal()}<div class="fhint">${hint}</div>`;
  }
  // One menu for every way: the structural one, then the slot's own.
  const current = mode === "value" ? slotMode(b, field.key) : mode;
  const ways = (field.modes ?? []).filter((m): m is "properties" | "items" => m !== "value");
  row.headControl = sourceMenu(
    [
      ...ways.map((m) => ({ id: m, label: t(`custom-input.mode-${m}`) })),
      { id: "literal", label: t("source.fixed") },
      ...sources().filter((s) => slot?.sources.includes(s.id)),
    ],
    current,
    (next) => {
      if (next === current) return;
      if (next === "properties" || next === "items") switchMode(row, field, next);
      else switchMode(row, field, "value", next as SlotMode);
    },
    t("custom-input.mode-label", { field: label }),
    current !== (ways[0] ?? "literal"),
  );
  return keyed(mode, body);
}

/** An object by property: a field row per property, on a rail. */
function propertiesBody(row: AiviFieldRow, field: FieldMeta, label: string): TemplateResult {
  return html`<div class="subfields foldbody" role="group" aria-label=${t("custom-input.properties-label", { field: label })}>${(
    field.properties ?? []
  ).map(
    (p) =>
      html`<aivi-field-row class="field" data-key=${p.key} .editor=${row.editor} .field=${p}></aivi-field-row>`,
  )}</div>`;
}

/** A list item by item: a row per item ("Car 1"), each removable down to
 * the items the list can't do without, and a button that adds one up to
 * its `maxItems`. */
function itemsBody(row: AiviFieldRow, field: FieldMeta, label: string): TemplateResult {
  const b = row.bindings;
  const editor = row.editor;
  const count = itemCount(field, b);
  const max = field.input?.max_items ?? Number.POSITIVE_INFINITY;
  const element = field.element?.label || t("custom-input.item");
  const changed = (): void => {
    row.requestUpdate();
    editor.schedulePreview();
    editor.updateValidation();
  };
  const fewest = fewestItems(field);
  const items = Array.from({ length: count }, (_, i) => itemField(field, i)).map((item, i) =>
    item
      ? html`<aivi-field-row
          class="field item"
          data-key=${item.key}
          .editor=${editor}
          .field=${item}
          .onRemove=${
            count > fewest
              ? () => {
                  removeItem(b, field.key, i, count);
                  changed();
                }
              : null
          }
        ></aivi-field-row>`
      : nothing,
  );
  const add =
    count < max
      ? html`<button type="button" class="btn quiet small additem" @click=${() => {
          seedItems(field, b, count + 1);
          changed();
        }}>${t("custom-input.item-add", { item: element.toLowerCase() })}</button>`
      : nothing;
  return html`<div class="subfields foldbody items" role="group" aria-label=${t("custom-input.items-label", { field: label })}>${items}</div><div class="rowfoot">${add}${
    Number.isFinite(max)
      ? html`<div class="count" role="status">${t("checklist.count", { count, max })}</div>`
      : nothing
  }</div>`;
}

/** Remove item `index` of the list at `addr`: what each later item holds
 * moves up one place (`cars.2.name` to `cars.1.name`). */
export function removeItem(b: Bindings, addr: string, index: number, count: number): void {
  const pattern = new RegExp(
    `^${addr.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\.(\\d+)(?=$|\\.|__)`,
  );
  const moved: Bindings = {};
  for (const key of Object.keys(b)) {
    const match = pattern.exec(key);
    if (!match) continue;
    const at = Number(match[1]);
    const value = b[key];
    delete b[key];
    if (at === index) continue;
    moved[at > index ? `${addr}.${at - 1}${key.slice(match[0].length)}` : key] =
      value as Bindings[string];
  }
  Object.assign(b, moved);
  b[inputKey(addr, "count")] = count - 1;
}

/** What the last preview leaves out of the values, under the row it is
 * about (its address). */
export function problemNotes(problems: readonly ValueProblem[] | undefined, addr: string): unknown {
  const mine = (problems ?? []).filter((p) => p.address === addr);
  if (!mine.length) return nothing;
  return html`<div class="vproblems" role="status">${mine.map((p) => note("warn", p.message))}</div>`;
}
