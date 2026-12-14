# Custom template endpoints

The Aivi API calls the integration makes for custom templates. They are
not in the public OpenAPI document yet, so `aivi-openapi.json` has none of
them and the contract tests don't check them. This file says what the
integration relies on; keep it apart from the vendored document, and drop
it once the public document carries these endpoints.

## Listing a custom widget or Live Activity

`GET /widgets` and `GET /activities` list it with `"template": "custom"`.
Nothing else in the item changes.

## Which version a resource draws

`GET /templates?owner=any` pages like the other listings (`items`,
`next_cursor`). Each item:

```json
{
  "id": "tpl_...",
  "name": "Plant",
  "mine": true,
  "released": {"version_id": "ver_...", "number": "1.2"},
  "update_available": false,
  "pinned": [
    {"kind": "widget", "id": "...", "slug": "plant", "version_id": "ver_..."}
  ]
}
```

`released` is null for a template with no release. A 503 with
`{"code": "rendering_disabled"}` means templates of others are off; the
integration then lists without `owner` (the account's own templates). A
404 means an Aivi API without custom templates.

## A version's inputs and actions

- `GET /templates/{template_id}/versions/{version_id}`: the owner's view,
  any version. The integration reads `number` and `body` (the template
  document) from it.
- `GET /templates/versions/{version_id}/source`: `{"version_id", "source"}`,
  the document as JSON text. For someone else's template only its current
  release; anything else is a 404.

The integration reads only `inputs` (a JSON Schema subset) and `actions`
(`{id: {"kind": "button" | "toggle"}}`) from the document.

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
