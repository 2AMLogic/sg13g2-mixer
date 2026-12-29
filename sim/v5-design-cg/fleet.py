"""Grade a V5 batch shard using the record produced by this invocation."""
import json
import math
import sys

import bench


def main(argv=None):
    args = bench.parse_args(argv)
    status, path = bench.run_with_record(args)
    if path is None or not path.is_file():
        print("V5 shard produced no record", file=sys.stderr)
        return status or 1
    if status == bench.EXIT_STOPPED or args.en != 0:
        return status

    with path.open(encoding="utf-8") as fh:
        record = json.load(fh)
    nominal = record.get("measured", {}).get("cg_db_nominal")
    if (status == 1 and record.get("pass") is False
            and record.get("control", {}).get("is_control") is True
            and record["control"].get("enable_v") == 0
            and isinstance(nominal, (int, float)) and math.isfinite(nominal)
            and nominal < bench.CG_FLOOR_DB
            and record.get("failures") == [bench.gain_floor_failure(nominal)]):
        print("V5 negative control failed only the gain floor")
        return 0
    print("V5 negative control did not produce the expected gain-floor failure", file=sys.stderr)
    return status or 1


if __name__ == "__main__":
    sys.exit(main())
