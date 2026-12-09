"""Download the jars pinned in tools/jars.lock into a directory, verifying every SHA-256.

Used by the close-spark image build (stdlib only, so it runs before anything else is installed).
A file that already exists with the right hash is kept; anything else is downloaded again, and a
hash mismatch fails the build. Maven Central answers a busy client with 429 (CI met it): a 429, a
5xx or a dropped connection is tried again, after the Retry-After it asks for or a doubling pause.

    python tools/fetch_jars.py /opt/close/jars
"""

from __future__ import annotations

import hashlib
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

LOCK = Path(__file__).resolve().parent / "jars.lock"
ATTEMPTS = 6
MAX_PAUSE_S = 60.0


def _pause(error: Exception, attempt: int) -> float | None:
    """How long to wait before trying again after ``error``, or None if it isn't worth trying again."""
    if isinstance(error, urllib.error.HTTPError):
        if error.code != 429 and error.code < 500:
            return None  # a 404 or a 403 won't change
        after = error.headers.get("Retry-After", "") if error.headers else ""
        if after.strip().isdigit():
            return min(float(after), MAX_PAUSE_S)
    elif not isinstance(error, urllib.error.URLError | TimeoutError | ConnectionError):
        return None
    return min(2.0**attempt, MAX_PAUSE_S)


def download(
    url: str,
    target: Path,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """``url``'s bytes into ``target``, tried up to ATTEMPTS times."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with opener(url, timeout=120) as resp, target.open("wb") as out:  # only Maven Central https URLs come here
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
            return
        except Exception as exc:  # urllib raises HTTPError, URLError, timeouts and resets
            pause = _pause(exc, attempt)
            if pause is None or attempt == ATTEMPTS:
                raise
            print(f"{url}: {exc}; trying again in {pause:.0f}s", flush=True)
            sleep(pause)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(dest: Path, lock: Path = LOCK) -> int:
    jars = tomllib.loads(lock.read_text(encoding="utf-8"))["jar"]
    dest.mkdir(parents=True, exist_ok=True)
    for jar in jars:
        target = dest.joinpath(jar["file"])
        if target.exists() and _sha256(target) == jar["sha256"]:
            continue
        if not jar["url"].startswith("https://repo1.maven.org/maven2/"):
            raise SystemExit(f"refusing non-Maven-Central URL: {jar['url']}")
        partial = target.with_suffix(".part")
        download(jar["url"], partial)  # a Maven Central https URL, checked above
        actual = _sha256(partial)
        if actual != jar["sha256"]:
            partial.unlink()
            raise SystemExit(f"sha256 mismatch for {jar['coordinate']}: expected {jar['sha256']}, got {actual}")
        partial.replace(target)
        print(f"fetched {jar['coordinate']}")
    extra = {p.name for p in dest.glob("*.jar")} - {j["file"] for j in jars}
    if extra:
        raise SystemExit(f"unexpected jars in {dest}: {sorted(extra)}")
    print(f"{len(jars)} jars verified in {dest}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: fetch_jars.py <dest-dir>")
    sys.exit(fetch(Path(sys.argv[1])))
