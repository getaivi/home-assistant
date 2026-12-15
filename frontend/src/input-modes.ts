// How a custom template's object or array input is fed, read from the
// bindings: by property, from entities, or as one value
// (custom-inputs.ts draws the controls). Kept apart so the editor's
// validation reads it without the controls.

import { asString, asStringArray, type Bindings } from "./types/bindings";
import type { FieldMeta, InputMode } from "./types/meta";
import { hasValue } from "./value-source";

/** The keys an object or array input keeps beside its slot's markers. */
export type InputMarker = "mode" | "entities" | "read";

export function inputKey(addr: string, marker: InputMarker): string {
  return `${addr}__${marker}`;
}

/** How the input at `field.key` is fed now: a stored way it offers, else
 * as one value. */
export function inputMode(field: FieldMeta, b: Bindings): InputMode {
  const stored = asString(b[inputKey(field.key, "mode")]);
  return field.modes?.includes(stored as InputMode) ? (stored as InputMode) : "value";
}

/** Whether the bindings hold anything for an input or its properties. */
function holdsAny(b: Bindings, addr: string): boolean {
  return Object.keys(b).some(
    (key) => key === addr || key.startsWith(`${addr}__`) || key.startsWith(`${addr}.`),
  );
}

/** A new form's way of feeding each object and list that holds nothing
 * yet: an object by property and a list of objects from entities, the
 * ways that need no JSON. Nested objects too. */
export function seedModes(fields: readonly FieldMeta[], b: Bindings): void {
  for (const field of fields) {
    if (!field.modes || holdsAny(b, field.key)) continue;
    const first = field.modes[0];
    if (first === "properties") {
      b[inputKey(field.key, "mode")] = first;
      seedModes(field.properties ?? [], b);
    } else if (first === "entities" && field.item?.properties)
      b[inputKey(field.key, "mode")] = first;
  }
}

/** Whether an object or array input is fed enough to send: by property,
 * every property it needs and some; from entities, some entity. `null`
 * for an input fed as one value (the slot's rule applies). */
export function inputBound(field: FieldMeta, b: Bindings): boolean | null {
  switch (inputMode(field, b)) {
    case "properties": {
      const props = field.properties ?? [];
      return (
        props.filter((p) => p.required).every((p) => fieldBound(p, b)) &&
        props.some((p) => fieldBound(p, b))
      );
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
