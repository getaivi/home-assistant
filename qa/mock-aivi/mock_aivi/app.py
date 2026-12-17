"""Routing: the mock-only routes, then the Aivi API's, validated against
the schema both ways."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from openapi_core.contrib.werkzeug import WerkzeugOpenAPIRequest
from openapi_core.templating.paths.exceptions import (
    OperationNotFound,
    PathNotFound,
)
from werkzeug.wrappers import Request, Response

from . import state
from .admin import admin, status_page
from .events import command, stream_events
from .listings import listing
from .pinned import REFUSALS, ROUTE, pinned_body, values_errors
from .pushes import patch_activity, patch_widget, record
from .responses import account, inactive, json_response, unauthorized
from .schema import OPENAPI, check_response, strict_json, validation_failure


def gate(request: Request) -> Response | None:
    """The token, then the subscription, as Aivi checks them first; None
    lets the request through."""
    auth = request.headers.get("Authorization", "")
    scheme, _, token = auth.partition(" ")
    # "invalid" is the token the mock refuses, not a credential.
    if scheme != "Token" or not token or token == "invalid":  # noqa: S105
        return unauthorized()
    if request.path == "/account":
        # The one route that answers whatever the subscription.
        with state.LOCK:
            state.STATE["account_checks"] += 1
        return account()
    if not state.STATE["active"]:
        with state.LOCK:
            state.STATE["answered_402"] += 1
        return inactive()
    return None


def api(request: Request) -> Response:
    """An Aivi API route, validated against the schema both ways. As in
    Aivi, the token and the subscription are checked before the body."""
    result = OPENAPI.unmarshal_request(WerkzeugOpenAPIRequest(request))
    unrouted = [
        e for e in result.errors if isinstance(e, PathNotFound | OperationNotFound)
    ]
    if unrouted:
        return validation_failure(unrouted[0])
    if (refused := gate(request)) is not None:
        return refused
    raw = request.get_data()
    if raw and (refused := strict_json(raw)) is not None:
        return refused
    if result.errors:
        return validation_failure(result.errors[0])
    path = request.path
    if path == "/widgets":
        return listing(request, "w", state.widgets())
    if path == "/activities":
        return listing(request, "a", state.activities())
    if path == "/events":
        return stream_events(request)
    body = json.loads(raw)
    if path.startswith("/widgets/"):
        return patch_widget(path.removeprefix("/widgets/"), body)
    return patch_activity(path.removeprefix("/activities/"), body)


def _custom(request: Request) -> Response | None:
    """A custom template's route (pinned.py), or None for any other."""
    match = ROUTE.match(request.path)
    if match is None:
        return None
    collection, slug, template = match.groups()
    listed = state.widgets() if collection == "widgets" else state.activities()
    item = next((i for i in listed if i["slug"] == slug), None)
    if template and request.method == "GET":
        if (refused := gate(request)) is not None:
            return refused
        if item is None:
            noun = "Widget" if collection == "widgets" else "Activity"
            return json_response(404, {"detail": f"{noun} not found"})
        with state.LOCK:
            switches = dict(state.TEMPLATES.get((collection, slug), {}))
        code = switches.get("refuse")
        body = pinned_body(
            collection,
            slug,
            revision=switches.get("revision", 0),
            draft=switches.get("draft", False),
        )
        if body is None:
            code = "not_custom_template"
        if code is not None:
            status, text = REFUSALS[code]
            return json_response(status, {"detail": text, "code": code})
        return json_response(200, body)
    if template or item is None or item["template"] != "custom":
        return None
    if request.method != "PATCH":
        return None
    if (refused := gate(request)) is not None:
        return refused
    body = json.loads(request.get_data() or b"{}")
    content = body.get("content")
    if not isinstance(content, dict):
        return json_response(422, {"detail": "content must be an object"})
    if "template" in content:
        return json_response(400, {"detail": "Template mismatch"})
    values = {k: v for k, v in content.items() if k != "tap_url"}
    if errors := values_errors(collection, slug, values):
        detail_text = "; ".join(
            f"{e['pointer'] or '/'}: {e['message']}" for e in errors
        )
        refused = {"detail": detail_text, "code": "values_invalid", "errors": errors}
        print(f"[refused] {request.method} {request.path}: {detail_text}", flush=True)
        with state.LOCK:
            state.REFUSALS.insert(
                0,
                {
                    "at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "request": f"{request.method} {request.path}",
                    "status": 422,
                    "detail": detail_text,
                },
            )
            del state.REFUSALS[50:]
        return json_response(422, refused)
    if collection == "widgets":
        record(slug, content)
        return json_response(
            200, {"content": content, "stale_after": body.get("stale_after")}
        )
    lifecycle = body.get("state")
    with state.LOCK:
        if lifecycle == "ONGOING":
            state.ONGOING.setdefault(slug, str(uuid.uuid4()))
        else:
            state.ONGOING.pop(slug, None)
    record(f"{slug} (activity) · {lifecycle}", content, activity=slug)
    return json_response(200, {"state": lifecycle, "content": content})


@Request.application
def app(request: Request) -> Response:
    path = request.path
    if request.method == "GET" and path == "/":
        return status_page(request)
    if request.method == "GET" and path == "/pushes.json":
        with state.LOCK:
            return json_response(200, list(state.PUSHES))
    if request.method == "GET" and path == "/refusals.json":
        with state.LOCK:
            return json_response(200, list(state.REFUSALS))
    if request.method == "GET" and path == "/state.json":
        with state.LOCK:
            return json_response(200, {k: state.STATE[k] for k in sorted(state.STATE)})
    if request.method == "POST" and path == "/command":
        return command(json.loads(request.get_data() or b"{}"))
    if request.method == "POST" and path.startswith("/admin/"):
        return admin(path, json.loads(request.get_data() or b"{}"))
    if (custom := _custom(request)) is not None:
        return custom
    response = api(request)
    if response.mimetype == "text/event-stream":
        return response
    response = check_response(request, response)
    if response.status_code in (400, 422):
        refused = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "request": f"{request.method} {request.full_path.rstrip('?')}",
            "status": response.status_code,
            "detail": json.loads(response.get_data())["detail"],
        }
        print(f"[refused] {json.dumps(refused)}", flush=True)
        with state.LOCK:
            state.REFUSALS.insert(0, refused)
            del state.REFUSALS[50:]
    return response
