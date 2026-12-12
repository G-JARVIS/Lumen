"""Export the API's OpenAPI document without running a server.

Usage (from apps/api, with the API's virtualenv):
    python scripts/export_openapi.py ../web/src/lib/api/openapi.json

The web app generates its typed client from this file (`npm run gen:api` in apps/web).
Output is deterministic (sorted keys) so a diff shows real contract changes only.
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("APP_ENV", "development")  # no server, so no private JWT key needed

from lumen_api.main import create_app  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: export_openapi.py <output.json>", file=sys.stderr)
        return 2
    out = Path(sys.argv[1])
    spec = create_app().openapi()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n", "utf-8")
    print(f"wrote {out} ({len(spec['paths'])} paths)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
