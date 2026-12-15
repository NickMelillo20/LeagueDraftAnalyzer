"""Write the API's OpenAPI schema to a file, so the web app can generate TypeScript types.

Run (from engine/):  uv run python -m engine.api.export_openapi
Then (from web/):    npm run gen:api

The schema file is committed. CI regenerates it and fails if it differs, so the
frontend types can never silently drift from what the engine actually returns.
"""

import json
import sys
from pathlib import Path

from engine.api.main import app

DEFAULT_OUTPUT = Path(__file__).resolve().parents[3] / "openapi.json"  # engine/openapi.json


def main() -> int:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    # newline="\n": keep LF on Windows too, so the CI drift check compares like for like.
    output.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
