"""Verify large SELECT traces against a separate call counter on disposable data."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from minidb import Database, Schema
from minidb.btree import Tree
from minidb.pager import Pager

from .studio import seed

QUERY = (
    "SELECT station, region, elevation, active FROM observations "
    "WHERE elevation >= 240 ORDER BY elevation DESC LIMIT 24;"
)


def measure(db):
    counts = {f.__code__: 0 for f in (Pager.read, Tree.node, Schema.decode)}

    def observe(frame, event, arg):
        if event == "return" and frame.f_code in counts and arg is not None:
            counts[frame.f_code] += 1

    previous = sys.getprofile()
    sys.setprofile(observe)
    try:
        result, plan, trace = db.inspect_query(QUERY, trace=True, max_result_rows=2000)
    finally:
        sys.setprofile(previous)
    assert plan.scan == "range" and plan.index == "by_elevation"
    assert (trace.reads, trace.node_visits, trace.rows_decoded) == tuple(
        counts.values()
    )
    assert trace.rows_returned == len(result.rows) == 24
    assert len(trace.events) == 256 and trace.omitted == trace.reads - 256
    return result, trace


def main():
    for size in (3000, 12000):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "observations.mdb"
            seed(path, size)
            with Database.open(path) as db:
                expected = db.execute(QUERY, max_result_rows=2000)
                result, trace = measure(db)
                assert result == expected
                elevations = sorted((30 + i % 377 for i in range(size)), reverse=True)
                assert [r["elevation"] for r in result.rows] == elevations[:24]
                print(
                    f"{size} rows, {trace.reads} reads, {trace.node_visits} nodes, "
                    f"{trace.rows_decoded} decodes, {trace.rows_returned} returned, "
                    f"{len(trace.events)} retained, {trace.omitted} omitted"
                )


if __name__ == "__main__":
    main()
