"""Resolve the host Spark sessions' packages once, before the test suites start (CI).

``close_engine.session`` asks Ivy for Delta Lake (and hadoop-aws for S3) whenever a local session starts. Maven Central
answers a busy client with 429, and CI met it in the middle of a suite. This resolves the same packages up front, trying
again after a growing pause; Ivy keeps what it resolved, so every later session of the job, and spark-submit with the
same packages, finds the jars on disk.

    uv run python tools/warm_spark_jars.py
"""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable, Sequence

ATTEMPTS = 5
TIMEOUT_S = 900
SESSION = """
from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

from close_engine.session import bundled_hadoop_version

builder = SparkSession.builder.master("local[1]").appName("warm-spark-jars").config("spark.ui.enabled", "false")
packages = [f"org.apache.hadoop:hadoop-aws:{bundled_hadoop_version()}"]
spark = configure_spark_with_delta_pip(builder, extra_packages=packages).getOrCreate()
spark.range(1).count()
spark.stop()
"""


def pause(attempt: int) -> float:
    """Seconds to wait after the ``attempt``-th failure: 20, 40, 80, then 160 at most."""
    return min(20.0 * float(2 ** (attempt - 1)), 160.0)


def warm(run: Callable[[], int], sleep: Callable[[float], None] = time.sleep, attempts: int = ATTEMPTS) -> int:
    """Run ``run`` until it succeeds or ``attempts`` are spent; the attempt that succeeded, or 0."""
    for attempt in range(1, attempts + 1):
        if run() == 0:
            return attempt
        if attempt < attempts:
            print(f"resolving Spark's packages failed (attempt {attempt}): trying again in {pause(attempt):.0f} s")
            sleep(pause(attempt))
    return 0


def _session() -> int:
    done = subprocess.run([sys.executable, "-c", SESSION], check=False, timeout=TIMEOUT_S)  # nosec B603
    return done.returncode


def main(argv: Sequence[str]) -> int:
    del argv
    attempt = warm(_session)
    if not attempt:
        print(f"Spark's packages couldn't be resolved in {ATTEMPTS} attempts")
        return 1
    print(f"Spark's packages resolved (attempt {attempt}): later sessions read them from Ivy's cache")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
