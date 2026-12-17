"""Connect the Aivi account to the mock before Home Assistant first boots.

Runs from the homeassistant service's entrypoint, before ``/init``, so
Home Assistant is not running and nothing else writes ``.storage``.

Adds one config entry for the ``aivi`` domain, in the shape the config
flow creates (token ``dev``, the mock's base URL, title "Aivi"), to
``.storage/core.config_entries``, creating the file on a fresh config dir.

Runs once per config dir: a marker file records that it ran, so removing
or changing the entry later is never undone. A config dir that already
has an Aivi entry is only marked. ``AIVI_QA_ACCOUNT=0`` skips it (``make
e2e`` does, as its journeys connect the account through the flow).
"""

import json
import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path

CONFIG = Path("/config")
STORAGE = CONFIG / ".storage" / "core.config_entries"
MARKER = CONFIG / ".aivi-qa-account-seeded"
# Crockford base32, as in Home Assistant's ULID entry ids.
ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def main() -> None:
    if os.environ.get("AIVI_QA_ACCOUNT", "1") == "0" or MARKER.exists():
        return
    if STORAGE.exists():
        store = json.loads(STORAGE.read_text())
    else:
        store = {
            "version": 1,
            "minor_version": 5,
            "key": "core.config_entries",
            "data": {"entries": []},
        }
    entries = store["data"]["entries"]
    if not any(entry.get("domain") == "aivi" for entry in entries):
        now = datetime.now(UTC).isoformat()
        entries.append(
            {
                "created_at": now,
                "data": {
                    "token": "dev",
                    "base_url": os.environ["AIVI_BASE_URL"].rstrip("/"),
                },
                "disabled_by": None,
                "discovery_keys": {},
                "domain": "aivi",
                "entry_id": "".join(secrets.choice(ULID_ALPHABET) for _ in range(26)),
                "minor_version": 1,
                "modified_at": now,
                "options": {},
                "pref_disable_new_entities": False,
                "pref_disable_polling": False,
                "source": "user",
                "subentries": [],
                "title": "Aivi",
                "unique_id": None,
                "version": 1,
            }
        )
        STORAGE.parent.mkdir(parents=True, exist_ok=True)
        partial = STORAGE.with_suffix(".seeding")
        partial.write_text(json.dumps(store, indent=2))
        partial.replace(STORAGE)
        print("aivi qa: connected the Aivi account to the mock", file=sys.stderr)
    MARKER.touch()


if __name__ == "__main__":
    main()
