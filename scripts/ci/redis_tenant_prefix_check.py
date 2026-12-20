#!/usr/bin/env python3
# File Path: scripts/ci/redis_tenant_prefix_check.py
# Timestamp: 2026-12-20T22:00:00+08:00
# Version: v0.1
"""M1 S4, SAI-MS v1.2.0-rc.3 MS-BE-010 acceptance: Redis keys after the e2e run without the t:{tenant_id}: prefix: 0.

The application's keys expire within minutes (rate limit: 120 s), so a SCAN at the end of the live profiles can find
nothing and prove nothing. This script therefore records every key the live profiles touch:
  --record FILE   MONITOR the Redis of REDIS_URL and append the key of every key command to FILE (runs until killed;
                  start it before the live profiles)
  --check FILE    the recorded keys plus a SCAN of the keys still present: exit 1 when any key lacks the prefix, or
                  when no key was seen at all (then the live profiles did not exercise Redis and nothing was proved)
"""

import os
import re
import shlex
import sys

import redis

PREFIX = re.compile(r"^t:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:.+")
# Commands whose first argument is a key (the ones a client of this application could send).
KEY_COMMANDS = {
    "append", "decr", "decrby", "del", "exists", "expire", "expireat", "get", "getdel", "getex", "getset", "hdel",
    "hget", "hgetall", "hincrby", "hset", "hsetnx", "incr", "incrby", "incrbyfloat", "lpush", "lrange", "ltrim",
    "persist", "pexpire", "psetex", "rpush", "sadd", "set", "setex", "setnx", "smembers", "srem", "ttl", "type",
    "unlink", "zadd", "zrange", "zrangebyscore", "zrem", "zremrangebyscore",
}


def record(path: str) -> int:
    client = redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    with client.monitor() as monitor, open(path, "a", encoding="utf-8") as out:
        print("recording", flush=True)
        for entry in monitor.listen():
            try:
                parts = shlex.split(entry["command"])
            except ValueError:
                parts = entry["command"].split()
            if len(parts) >= 2 and parts[0].lower() in KEY_COMMANDS:
                out.write(parts[1] + "\n")
                out.flush()
    return 0


def check(path: str) -> int:
    client = redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    seen: set[str] = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            seen |= {line.rstrip("\n") for line in handle if line.strip()}
    present = set(client.scan_iter(count=1000))
    keys = seen | present
    bad = sorted(key for key in keys if not PREFIX.match(key))
    print(f"{len(keys)} distinct keys ({len(seen)} recorded during the live profiles, {len(present)} present now), "
          f"{len(bad)} without the tenant prefix")
    for key in bad[:20]:
        print(f"  no tenant prefix: {key!r}")
    if bad:
        return 1
    if not keys:
        print("no Redis key at all: the live profiles did not exercise any Redis path", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--record":
        return record(argv[1])
    if len(argv) == 2 and argv[0] == "--check":
        return check(argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
