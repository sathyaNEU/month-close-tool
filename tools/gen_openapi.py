"""The app's OpenAPI document, for the UI's generated types (Stage 9a).

    uv run python tools/gen_openapi.py [--check]

Writes ``frontend/src/api/openapi.json`` from the app's routes. ``--check`` fails when the committed file differs, like
the JSON Schema snapshots' drift check. ``npm run api:types`` then turns the file into TypeScript, with its own check,
so the UI can't call the API the way it no longer works without failing the build.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TARGET = REPO / "frontend" / "src" / "api" / "openapi.json"


def document() -> str:
    from close_app.main import create_app  # a late import: --help needs no app

    return json.dumps(create_app().openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the committed document differs")
    args = parser.parse_args()
    current = document()
    if args.check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != current:
            print(f"{TARGET.relative_to(REPO)} is out of date: run `uv run python tools/gen_openapi.py`")
            return 1
        print(f"{TARGET.relative_to(REPO)} is current")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(current, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
