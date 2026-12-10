"""Write a table "already in Databricks" on the local stack (Stage 15e-2): run inside the jobs container, which holds
the lake's writer key, with the emulator's own Spark settings (its pinned jars, Delta and S3A).

    docker compose exec -T jobs python - <location> <columns> <rows-json> [append|seed] < tools/stack_external_table.py

The stack has no workspace and no metastore, so a table registered from Databricks is a Delta table in the lake under
``external/<catalog>/<schema>/<table>`` (``PathTableResolver.registered_location``). This creates it with the given
columns (SQL, as ``CREATE TABLE`` takes them) if it isn't there and appends the rows (JSON objects, read with the
table's own schema): every time (``append``, the default), or only when it made the table (``seed``). It prints the
table's version as ``EXTERNAL_TABLE_VERSION <n>``. The end-to-end suite and the browser suite's sample data use it;
nothing in the app or the engine does.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

WRITER = r"""
import json, sys
from delta.tables import DeltaTable
from pyspark.sql import SparkSession
location, columns, rows, mode = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), sys.argv[4]
spark = SparkSession.builder.getOrCreate()
made = not DeltaTable.isDeltaTable(spark, location)
spark.sql(f"CREATE TABLE IF NOT EXISTS delta.`{location}` ({columns}) USING delta")
if rows and (made or mode == "append"):
    schema = spark.read.format("delta").load(location).schema
    lines = spark.sparkContext.parallelize([json.dumps(r) for r in rows])
    spark.read.schema(schema).json(lines).write.format("delta").mode("append").save(location)
print("EXTERNAL_TABLE_VERSION", spark.sql(f"DESCRIBE HISTORY delta.`{location}` LIMIT 1").first()["version"])
"""


def main(argv: list[str]) -> int:
    from close_jobs_emulator.__main__ import spark_base  # the jobs container's own: never on the host
    from close_jobs_emulator.runner import SCRUBBED_PREFIXES

    if len(argv) not in {3, 4} or "/external/" not in argv[0] or argv[3:] not in ([], ["append"], ["seed"]):
        raise SystemExit(
            "usage: stack_external_table.py <lake>/external/<c>/<s>/<t> <columns> <rows-json> [append|seed]"
        )
    args = [*argv[:3], argv[3] if len(argv) == 4 else "append"]
    jars, conf, child_env = spark_base(os.environ)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as program:
        program.write(WRITER)
    cmd = ["spark-submit", "--master", "local[1]", "--driver-memory", "1g", "--jars", jars]
    for key, value in conf.items():
        cmd += ["--conf", f"{key}={value}"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUBBED_PREFIXES)} | child_env
    try:
        return subprocess.run([*cmd, program.name, *args], env=env, check=False).returncode
    finally:
        os.unlink(program.name)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
