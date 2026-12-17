// A custom template's object and array inputs. Each can be fed three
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
// - an array **from entities**: an ordered list of entities, one item
//   each, and what each item reads of its entity (its state, an
//   attribute, its name, ...) per property;
// - as **one value**: JSON typed here, or an attribute or a template that
//   gives the whole object or list (the escape hatch).
//
// How it is fed is stored as `<address>__mode`; a list's number of
// items as `<address>__count`, its entities and reads as
// `<address>__entities` and `<address>__read`
// (custom_components/aivi/custom/nested.py reads them). What a field
// held under one way is remembered for the session when another is
// picked, as a slot's sources are (value-source.ts).

import { html, nothing, type TemplateResult } from "lit";
import { keyed } from "lit/directives/keyed.js";
import type { AiviFieldRow } from "./aivi-field-row";
import { sources } from "./const";
import { sourceable, sourceMenu } from "./field-source";
import { type TranslationKey, t } from "./i18n";
import { icon } from "./icons";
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
import { moveItem } from "./reorder";
import { asStringArray, type Bindings } from "./types/bindings";
import type { ValueProblem } from "./types/content";
import type { FieldMeta, InputMode, ItemPropertyMeta } from "./types/meta";
import { enumLabel } from "./util";
import { markerKeys, type SlotMode, setSlotMode, slotMode, swapSource } from "./value-source";

/** The keys a way of feeding holds, to remember when another is
 * picked. */
function modeKeys(b: Bindings, addr: string, mode: InputMode): string[] {
  if (mode === "value") return [addr, ...markerKeys(addr)];
  if (mode === "entities")
    return [inputKey(addr, "mode"), inputKey(addr, "entities"), inputKey(addr, "read")];
  return [
    inputKey(addr, "mode"),
    ...(mode === "items" ? [inputKey(addr, "count")] : []),
    ...Object.keys(b).filter((key) => key.startsWith(`${addr}.`)),
  ];
}

/** Switch how an input is fed: to a structural way (`next` "properties",
 * "items" or "entities"), or to one value with the slot's mode `slot`. */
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
  else if (mode === "entities") body = entitiesBody(row, field, label);
  else {
    const hint = t(
      field.kind === "array" ? "custom-input.value-hint-array" : "custom-input.value-hint-object",
    );
    body = html`${slot ? sourceable(row, field.key, slot, label, literal) : literal()}<div class="fhint">${hint}</div>`;
  }
  // One menu for every way: the structural one, then the slot's own.
  const current = mode === "value" ? slotMode(b, field.key) : mode;
  const ways = (field.modes ?? []).filter(
    (m): m is "properties" | "items" | "entities" => m !== "value",
  );
  row.headControl = sourceMenu(
    [
      ...ways.map((m) => ({ id: m, label: t(`custom-input.mode-${m}`) })),
      { id: "literal", label: t("source.fixed") },
      ...sources().filter((s) => slot?.sources.includes(s.id)),
    ],
    current,
    (next) => {
      if (next === current) return;
      if (next === "properties" || next === "items" || next === "entities")
        switchMode(row, field, next);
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

/** What a list's item reads of its entity (`<address>__read`). */
interface Read {
  source: string;
  attribute?: string;
  value?: string | number | boolean;
}

type Reads = Record<string, Read>;

function readsOf(b: Bindings, addr: string): Reads {
  const raw = b[inputKey(addr, "read")];
  return typeof raw === "object" && raw !== null && !Array.isArray(raw)
    ? (raw as unknown as Reads)
    : {};
}

function setRead(b: Bindings, addr: string, name: string, read: Read | null): void {
  const reads = { ...readsOf(b, addr) };
  if (read) reads[name] = read;
  else delete reads[name];
  b[inputKey(addr, "read")] = reads as unknown as Bindings[keyof Bindings];
}

/** The reads a property offers, by what it holds. */
function readSources(p: { kind: string; input: { type: string; format?: string } }): string[] {
  const { type, format } = p.input;
  if (p.kind === "object" || p.kind === "array") return ["attribute", "fixed"];
  if (type === "number" || type === "integer" || type === "boolean")
    return ["state", "attribute", "fixed"];
  return [
    "state",
    "attribute",
    "name",
    "entity_id",
    ...(format === "date-time" ? ["last_reported"] : []),
    "fixed",
  ];
}

/** A list from entities: the ordered entities, a picker to add one, and
 * what each item reads. */
function entitiesBody(row: AiviFieldRow, field: FieldMeta, label: string): TemplateResult {
  const b = row.bindings;
  const editor = row.editor;
  const addr = field.key;
  const key = inputKey(addr, "entities");
  const ids = asStringArray(b[key]);
  const max = field.input?.max_items ?? Number.POSITIVE_INFINITY;
  const states = editor.panel.hass.states;
  const nameOf = (id: string): string => states[id]?.attributes.friendly_name || id;
  const changed = (next: string[]): void => {
    b[key] = next;
    row.requestUpdate();
    editor.schedulePreview();
    editor.updateValidation();
  };
  const list = ids.map((id, i) => {
    const name = nameOf(id);
    return html`<div class="ordrow" role="listitem" data-id=${id}><div class="ordhead"><span class="i">${String(i + 1)}</span><span class="n">${name}</span><span class="eid">${id}</span><span class="rowacts"><button
        type="button" class="mv" title=${t("common.move-up")}
        aria-label=${t("checklist.move-up", { name })}
        ?disabled=${i === 0}
        @click=${() => changed(moveItem(ids, i, i - 1))}
      >${icon("arrow-up")}</button><button
        type="button" class="mv" title=${t("common.move-down")}
        aria-label=${t("checklist.move-down", { name })}
        ?disabled=${i === ids.length - 1}
        @click=${() => changed(moveItem(ids, i, i + 1))}
      >${icon("arrow-down")}</button><button
        type="button" class="mv rm" title=${t("common.remove")}
        aria-label=${t("checklist.remove", { name })}
        @click=${() => changed(ids.filter((x) => x !== id))}
      >${icon("close")}</button></span></div></div>`;
  });
  const full = ids.length >= max;
  const available = editor.panel.entities().filter((o) => !ids.includes(o.id));
  const foot = html`<div class="rowfoot">${
    full
      ? html`<div class="fhint rowfull">${t("checklist.full", { max })}</div>`
      : html`<aivi-entity-combobox
          class="cbx rowadd"
          .picker=${true}
          .options=${available}
          .label=${t("checklist.add-label")}
          .placeholder=${ids.length ? t("checklist.add-more") : t("checklist.add")}
          .value=${null}
          .onSelect=${(id: string | null) => {
            if (id && !ids.includes(id)) changed([...ids, id]);
          }}
        ></aivi-entity-combobox>`
  }${
    Number.isFinite(max)
      ? html`<div class="count" role="status">${t("checklist.count", { count: ids.length, max })}</div>`
      : nothing
  }</div>`;
  const item = field.item;
  const props: ItemPropertyMeta[] = item?.properties ?? [];
  const reads = item
    ? props.length
      ? props.map((p) => readRow(row, field, p.name, p.label, p))
      : [readRow(row, field, "", t("custom-input.read-item"), { ...item, required: false })]
    : [];
  return html`<div class="checks inlist"><div
      class="ordlist" role="list"
      aria-label=${t("custom-input.entities-label", { field: label })}
      style=${ids.length ? "" : "display:none"}
    >${list}</div>${foot}</div><div class="fhint">${t("custom-input.entities-hint")}</div><div class="reads foldbody" role="group" aria-label=${t("custom-input.reads-title")}><div class="fgl">${t("custom-input.reads-title")}</div>${reads}</div>`;
}

/** One property's read: what it takes of each entity, and the attribute
 * or fixed value that needs. `name` is "" for items of one value. */
function readRow(
  row: AiviFieldRow,
  field: FieldMeta,
  name: string,
  label: string,
  p: Pick<ItemPropertyMeta, "kind" | "options" | "required" | "input"> & { hint?: string },
): TemplateResult {
  const b = row.bindings;
  const addr = field.key;
  // Items of one value read their state unless told otherwise.
  const read = readsOf(b, addr)[name] ?? (name === "" ? { source: "state" } : null);
  const offered = readSources(p);
  const set = (next: Read | null): void => {
    setRead(b, addr, name, next);
    row.requestUpdate();
    row.editor.schedulePreview();
    row.editor.updateValidation();
  };
  const menu = html`<select
      aria-label=${t("custom-input.read-label", { property: label })}
      @change=${(e: Event) => {
        const source = (e.target as HTMLSelectElement).value;
        set(source ? { source } : null);
      }}
    ><option value="" ?selected=${!read}>${
      p.required ? t("custom-input.read-choose") : t("custom-input.read-none")
    }</option>${offered.map(
      (source) =>
        html`<option value=${source} ?selected=${read?.source === source}>${t(
          `custom-input.read-${source}` as TranslationKey,
        )}</option>`,
    )}</select>`;
  const extra =
    read?.source === "attribute"
      ? attributeSelect(row, label, read, (attribute) => set({ source: "attribute", attribute }))
      : read?.source === "fixed"
        ? fixedInput(label, p, read, (value) =>
            set({ source: "fixed", ...(value === undefined ? {} : { value }) }),
          )
        : nothing;
  const badge = p.required
    ? html`<span class=${`freq${read ? " done" : ""}`}>${read ? icon("check") : t("common.required")}</span>`
    : nothing;
  return html`<div class="ctl readrow" data-read=${name}><span class="k">${label}${badge}</span><div class="readctl">${menu}${extra}${
    p.hint ? html`<div class="fhint">${p.hint}</div>` : nothing
  }</div></div>`;
}

/** The attribute a read takes: the attributes the list's entities have. */
function attributeSelect(
  row: AiviFieldRow,
  label: string,
  read: Read,
  onPick: (attribute: string) => void,
): TemplateResult {
  const states = row.editor.panel.hass.states;
  const ids = asStringArray(row.bindings[inputKey(row.field.key, "entities")]);
  const names = new Set<string>();
  for (const id of ids)
    for (const attribute of Object.keys(states[id]?.attributes ?? {})) names.add(attribute);
  if (read.attribute) names.add(read.attribute);
  if (!names.size) return html`<div class="fhint">${t("custom-input.read-attribute-none")}</div>`;
  return html`<select
      aria-label=${t("custom-input.read-attribute-label", { property: label })}
      @change=${(e: Event) => onPick((e.target as HTMLSelectElement).value)}
    ><option value="" ?selected=${!read.attribute}>${t("custom-input.read-attribute-pick")}</option>${[
      ...names,
    ]
      .sort()
      .map(
        (name) => html`<option value=${name} ?selected=${read.attribute === name}>${name}</option>`,
      )}</select>`;
}

/** One fixed value for every item: a choice, a number, or text (JSON for
 * an object or a list). */
function fixedInput(
  label: string,
  p: Pick<ItemPropertyMeta, "kind" | "options">,
  read: Read,
  onChange: (value: string | number | undefined) => void,
): TemplateResult {
  const aria = t("custom-input.read-fixed-label", { property: label });
  if (p.kind === "enum")
    return html`<select aria-label=${aria} @change=${(e: Event) => onChange((e.target as HTMLSelectElement).value || undefined)}><option value="">${t(
      "common.none",
    )}</option>${(p.options ?? []).map(
      (o) =>
        html`<option value=${o} ?selected=${String(read.value ?? "") === o}>${enumLabel("custom", o)}</option>`,
    )}</select>`;
  const number = p.kind === "number_literal";
  return html`<input
      type="text" spellcheck="false"
      inputmode=${number ? "decimal" : nothing}
      aria-label=${aria}
      placeholder=${p.kind === "object" || p.kind === "array" ? t("custom-input.read-json-placeholder") : nothing}
      value=${read.value === undefined ? "" : String(read.value)}
      @input=${(e: Event) => {
        const raw = (e.target as HTMLInputElement).value;
        const n = Number.parseFloat(raw);
        onChange(raw.trim() === "" ? undefined : number && !Number.isNaN(n) ? n : raw);
      }}
    />`;
}

/** What the last preview leaves out of the values, under the row it is
 * about (its address). */
export function problemNotes(problems: readonly ValueProblem[] | undefined, addr: string): unknown {
  const mine = (problems ?? []).filter((p) => p.address === addr);
  if (!mine.length) return nothing;
  return html`<div class="vproblems" role="status">${mine.map((p) => note("warn", p.message))}</div>`;
}
