# Custom template endpoints

The Aivi API calls the integration makes for custom templates. They are
not in the public OpenAPI document yet, so `aivi-openapi.json` has none of
them and the contract tests don't check them. This file says what the
integration relies on; keep it apart from the vendored document, and drop
it once the public document carries these endpoints.

## Listing a custom widget or Live Activity

`GET /widgets` and `GET /activities` list it with `"template": "custom"`.
Nothing else in the item changes.

## Which version a resource draws, and its document

`GET /widgets/{slug}/template` and `GET /activities/{slug}/template`, with
the API token, answer the version the resource pins, whoever's template it
is and whichever version (a draft through Develop, an older release of
someone else's template):

```json
{
  "template_id": "0193...",
  "version_id": "0193...",
  "name": "Car Charging",
  "number": "1.0",
  "released": true,
  "hash": "<sha256 of the canonical document>",
  "document": {"inputs": {...}, "actions": {...}, "...": "..."}
}
```

`number` is null for a draft (`released: false`). A draft can change under
the same `version_id`; `hash` says it did. `name` is the template's name;
the panel names a version by its number when it is missing. The document
may come as JSON text too.

The integration reads only `inputs` (a JSON Schema subset) and `actions`
(`{id: {"kind": "button" | "toggle"}}`) from the document; everything else
in it (`assets`, `image.interpolation`, ...) is left alone. From `inputs`
it builds the form: an object property by property, and every array item
by item (up to `maxItems`, at least `minItems`), nested as deep as the
schema goes; any input can instead take its whole value as JSON, from an
attribute or from a template.

Refusals, and what the integration does with them:

| Answer | Reason in the panel | A stored binding |
|---|---|---|
| 404 `not_custom_template` | `not_custom` | stops |
| 404 `version_unavailable` | `unavailable` | runs as it is |
| 503 `rendering_disabled` | `unavailable` | runs as it is |
| 410 `template_removed` | `removed` | stops |
| 404 `{"detail": "Not Found"}` (no such call) | `unsupported` | runs as it is |
| other 404 (no such widget or activity) | `gone` | runs as it is |
| unreachable, other 503 | `cannot_connect` | runs as it is |

## Pushing values

`PATCH /widgets/{slug}` and `PUT /activities/{slug}` take the values by
input name as `content`, with no `template` key; `tap_url` is allowed. A
422 with `{"code": "values_invalid", "errors": [{"pointer", "message"}]}`
says which values don't fit. A 503 with `{"code": "checker_unavailable"}`
is temporary.

## Presses

`widget.action.v1` and `activity.action.v1` events as for built-in
templates; `data` adds `data`, the control's own data as the template
computed it. Every press is answered with a push: the phone waits 5 s for
a button and 15 s for a toggle.
