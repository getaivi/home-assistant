// How a custom template's object or array input is fed, read from the
// bindings: by property, item by item, from entities, or as one value
// (custom-inputs.ts draws the controls). Kept apart so the editor's
// validation reads it without the controls.

import { asString, asStringArray, type Bindings } from "./types/bindings";
import type { FieldMeta, InputMode } from "./types/meta";
import { hasValue } from "./value-source";

/** The keys an object or array input keeps beside its slot's markers. */
export type InputMarker = "mode" | "entities" | "read" | "count";

export function inputKey(addr: string, marker: InputMarker): string {
  return `${addr}__${marker}`;
}

/** How the input at `field.key` is fed now: a stored way it offers, else
 * as one value. */
export function inputMode(field: FieldMeta, b: Bindings): InputMode {
  const stored = asString(b[inputKey(field.key, "mode")]);
  return field.modes?.includes(stored as InputMode) ? (stored as InputMode) : "value";
}

/** The fewest fixed items a list keeps: its `minItems`, and one for a
 * list the template needs. */
export function fewestItems(field: FieldMeta): number {
  return Math.max(field.input?.min_items ?? 0, field.required ? 1 : 0);
}

/** How many fixed items a list has (`<key>__count`), cut to its
 * `maxItems`. */
export function itemCount(field: FieldMeta, b: Bindings): number {
  const raw = b[inputKey(field.key, "count")];
  const count = typeof raw === "number" && Number.isInteger(raw) && raw > 0 ? raw : 0;
  return Math.min(count, field.input?.max_items ?? count);
}

/** The row of a list's item `index`: the list's `element`, its addresses
 * at `<key>.<index>`, labelled "Car 1". */
export function itemField(field: FieldMeta, index: number): FieldMeta | null {
  const element = field.element;
  if (!element) return null;
  const from = `${field.key}.*`;
  const to = `${field.key}.${index}`;
  const at = (meta: FieldMeta): FieldMeta => ({
    ...meta,
    key:
      meta.key === from || meta.key.startsWith(`${from}.`)
        ? to + meta.key.slice(from.length)
        : meta.key,
    ...(meta.properties ? { properties: meta.properties.map(at) } : {}),
    ...(meta.element ? { element: at(meta.element) } : {}),
  });
  return {
    ...at(element),
    label: `${element.label ?? ""} ${index + 1}`.trim(),
    required: index < fewestItems(field),
  };
}

/** Whether the bindings hold anything for an input or its properties. */
function holdsAny(b: Bindings, addr: string): boolean {
  return Object.keys(b).some(
    (key) => key === addr || key.startsWith(`${addr}__`) || key.startsWith(`${addr}.`),
  );
}

/** A new item's (or a new form's) way of feeding each object and list
 * that holds nothing yet: an object by property, a list item by item
 * (with the items it can't do without) or from entities, the ways that
 * need no JSON. Nested objects and items too. */
export function seedModes(fields: readonly FieldMeta[], b: Bindings): void {
  for (const field of fields) {
    if (!field.modes || holdsAny(b, field.key)) continue;
    const first = field.modes[0];
    if (first === "properties") {
      b[inputKey(field.key, "mode")] = first;
      seedModes(field.properties ?? [], b);
    } else if (first === "items" && field.element) {
      b[inputKey(field.key, "mode")] = first;
      seedItems(field, b, Math.max(1, fewestItems(field)));
    } else if (first === "entities" && field.item?.properties)
      b[inputKey(field.key, "mode")] = first;
  }
}

/** Give a list of fixed items `count` items, seeding the new ones. */
export function seedItems(field: FieldMeta, b: Bindings, count: number): void {
  const before = itemCount(field, b);
  b[inputKey(field.key, "count")] = count;
  for (let i = before; i < count; i++) {
    const item = itemField(field, i);
    if (item) seedModes([item], b);
  }
}

/** Whether an object or array input is fed enough to send: by property,
 * every property it needs and some; item by item, some item; from
 * entities, some entity. `null` for an input fed as one value (the
 * slot's rule applies). */
export function inputBound(field: FieldMeta, b: Bindings): boolean | null {
  switch (inputMode(field, b)) {
    case "properties": {
      const props = field.properties ?? [];
      return (
        props.filter((p) => p.required).every((p) => fieldBound(p, b)) &&
        props.some((p) => fieldBound(p, b))
      );
    }
    case "items": {
      const count = itemCount(field, b);
      const items = Array.from({ length: count }, (_, i) => itemField(field, i));
      return items.some((item) => !!item && fieldBound(item, b));
    }
    case "entities":
      return asStringArray(b[inputKey(field.key, "entities")]).length > 0;
    default:
      return null;
  }
}

function fieldBound(field: FieldMeta, b: Bindings): boolean {
  return inputBound(field, b) ?? hasValue(b, field.key);
}
