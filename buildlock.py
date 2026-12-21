#!/usr/bin/env python3
"""Advisory build lock for two or more machines sharing one file-synced folder.

All machines may work in the same folder tree. Before writing under an AREA
(a folder path relative to the shared root, e.g. "projects/api"), a session
claims it here. Claims are small JSON files in a lock directory that lives
inside the synced folder, so a file-sync tool carries them between machines.

Rules:
- One claim per area. Areas nest: a claim on "projects" blocks "projects/api"
  and the reverse.
- Claims expire after a TTL (default 90 min) unless refreshed with `beat`.
- Sync is not instant, so a claim is only confirmed after a settle delay with
  no earlier competing claim. Tie-break: earlier `ts`, then the machine's
  position in the machine list (so both sides must use the same list order).
- A machine only ever writes or deletes its OWN claim files, which avoids
  sync conflicts.

Configuration:
  --dir DIR             lock directory (env BUILDLOCK_DIR, default ./locks)
  --machines a,b        machine names  (env BUILDLOCK_MACHINES, default alpha,beta)

Usage (python3 -I buildlock.py ...):
  claim <area> --by <machine> --task "<what>" [--ttl MIN] [--settle SEC]
  beat <area> --by <machine>            refresh your claim
  release <area> --by <machine>
  status                                list live claims
  check <area> --by <machine>           exit 0 if you may write there, 3 if not
Exit codes: 0 ok, 3 held by another machine, 2 bad input.
"""
import argparse, json, os, re, sys, time

DEFAULT_MACHINES = ("alpha", "beta")
DEFAULT_TTL_MIN = 90
DEFAULT_SETTLE_S = 45


def _parse_machines(s):
    names = tuple(x.strip() for x in s.split(",") if x.strip())
    if len(names) < 2 or len(set(names)) != len(names):
        raise ValueError("need at least two distinct machine names")
    if any(re.search(r"[^A-Za-z0-9._-]", n) for n in names):
        raise ValueError("machine names may only use letters, digits, . _ -")
    return names


LOCKS = os.path.abspath(os.environ.get("BUILDLOCK_DIR") or "locks")
_ENV_ERROR = None
try:
    MACHINES = _parse_machines(os.environ.get("BUILDLOCK_MACHINES") or ",".join(DEFAULT_MACHINES))
except ValueError as _e:          # reported by main() as exit 2, not a traceback
    MACHINES, _ENV_ERROR = DEFAULT_MACHINES, "BUILDLOCK_MACHINES: %s" % _e


def _norm(area):
    a = area.replace("\\", "/").strip().strip("/")
    if not a or ".." in a.split("/") or len(a) > 200:
        raise ValueError("bad area")
    return a


def _fname(area, by):
    return "%s__%s.json" % (re.sub(r"[^A-Za-z0-9._-]+", "_", area), by)


def _overlap(a, b):
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _load_all(now=None):
    now = time.time() if now is None else now
    out = []
    if not os.path.isdir(LOCKS):
        return out
    for n in os.listdir(LOCKS):
        if not n.endswith(".json") or "sync-conflict" in n:  # skip conflict copies
            continue
        try:
            with open(os.path.join(LOCKS, n), encoding="utf-8") as f:
                c = json.load(f)
            if c.get("by") in MACHINES and c.get("expires", 0) > now:
                c["_file"] = n
                out.append(c)
        except (OSError, ValueError):
            continue
    return out


def _rank(c):
    return (c.get("ts", 0), MACHINES.index(c["by"]))


def blockers(area, by, now=None):
    """Live claims by OTHER machines that overlap area."""
    return [c for c in _load_all(now) if c["by"] != by and _overlap(c["area"], area)]


def _write(area, by, task, ttl_min, ts=None):
    os.makedirs(LOCKS, exist_ok=True)
    now = time.time()
    c = {"area": area, "by": by, "task": task[:200], "ts": ts if ts else now,
         "beat": now, "expires": now + ttl_min * 60}
    p = os.path.join(LOCKS, _fname(area, by))
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, p)
    return c


def claim(area, by, task, ttl_min=DEFAULT_TTL_MIN, settle=DEFAULT_SETTLE_S, sleep=time.sleep):
    area = _norm(area)
    b = blockers(area, by)
    if b:
        return 3, b
    mine = _write(area, by, task, ttl_min)
    sleep(settle)                      # let the sync tool deliver any competing claim
    b = [c for c in blockers(area, by) if _rank(c) < _rank(mine)]
    if b:
        release(area, by)
        return 3, b
    return 0, [mine]


def beat(area, by, ttl_min=DEFAULT_TTL_MIN):
    area = _norm(area)
    p = os.path.join(LOCKS, _fname(area, by))
    try:
        with open(p, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        return 2
    _write(area, by, old.get("task", ""), ttl_min, ts=old.get("ts"))
    return 0


def release(area, by):
    p = os.path.join(LOCKS, _fname(_norm(area), by))
    try:
        os.remove(p)
    except FileNotFoundError:
        pass
    return 0


def main(argv=None):
    global LOCKS, MACHINES
    ap = argparse.ArgumentParser(description="Advisory build lock for two or more machines on a synced folder")
    ap.add_argument("cmd", choices=["claim", "beat", "release", "status", "check"])
    ap.add_argument("area", nargs="?")
    ap.add_argument("--by")
    ap.add_argument("--task", default="")
    ap.add_argument("--ttl", type=int, default=DEFAULT_TTL_MIN)
    ap.add_argument("--settle", type=int, default=DEFAULT_SETTLE_S)
    ap.add_argument("--dir", help="lock directory (env BUILDLOCK_DIR, default ./locks)")
    ap.add_argument("--machines", help="comma-separated machine names (env BUILDLOCK_MACHINES)")
    a = ap.parse_args(argv)
    try:
        if a.dir:
            LOCKS = os.path.abspath(a.dir)
        if a.machines:
            MACHINES = _parse_machines(a.machines)
        elif _ENV_ERROR:
            raise ValueError(_ENV_ERROR)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if a.cmd == "status":
        cs = _load_all()
        if not cs:
            print("no live claims")
        for c in sorted(cs, key=_rank):
            print("%-8s %-45s until %s  %s" % (c["by"], c["area"],
                  time.strftime("%H:%M", time.localtime(c["expires"])), c.get("task", "")))
        return 0
    if not a.area or not a.by:
        print("area and --by are required", file=sys.stderr)
        return 2
    if a.by not in MACHINES:
        print("--by must be one of: %s" % ", ".join(MACHINES), file=sys.stderr)
        return 2
    try:
        if a.cmd == "claim":
            if not a.task:
                print("--task is required", file=sys.stderr)
                return 2
            rc, cs = claim(a.area, a.by, a.task, a.ttl, a.settle)
            for c in cs:
                print(("CLAIMED " if rc == 0 else "HELD by %s: " % c["by"]) + c["area"] + "  " + c.get("task", ""))
            return rc
        if a.cmd == "beat":
            return beat(a.area, a.by, a.ttl)
        if a.cmd == "release":
            return release(a.area, a.by)
        b = blockers(_norm(a.area), a.by)
        for c in b:
            print("HELD by %s: %s  %s" % (c["by"], c["area"], c.get("task", "")))
        return 3 if b else 0
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
