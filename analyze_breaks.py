#!/usr/bin/env python3
"""What coming back to a Claude Code session after more than an hour cost,
and how much work followed.

Reads the session files under ~/.claude/projects, main conversations only
(subagent threads are skipped). A "return" is a request sent more than one
hour after the request before it in the same session. It counts as a rebuild
when it writes 50,000 tokens or more into the cache, the same threshold as
analyze_cache.py. Prices are list prices from analyze_cache.py.

For each return it records the context size before the break, the cache-write
cost of the return, how many requests followed before the next long break or
the end of the session, and whether a compaction happened before the break or
between the break and the return.

Usage: analyze_breaks.py [--root DIR] [--since YYYY-MM-DD] [--until YYYY-MM-DD]
"""

import argparse
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from analyze_cache import COLD_WRITE, cost

HOUR = 3600
SHORT_VISIT = 5  # a return followed by this many requests or fewer


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def load(root: Path, since: date, until: date):
    reqs: dict[str, dict] = {}
    compacts = defaultdict(list)
    for f in root.glob("**/*.jsonl"):
        try:
            if datetime.fromtimestamp(f.stat().st_mtime).date() < since:
                continue
            with f.open() as fh:
                for line in fh:
                    if '"usage"' not in line and "compact_boundary" not in line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if row.get("isSidechain") or not row.get("timestamp"):
                        continue
                    sid = row.get("sessionId", "")
                    if row.get("subtype") == "compact_boundary":
                        meta = row.get("compactMetadata") or {}
                        compacts[sid].append(
                            (
                                ts(row["timestamp"]),
                                meta.get("trigger", "?"),
                                meta.get("preTokens"),
                                meta.get("postTokens"),
                            )
                        )
                        continue
                    if row.get("type") != "assistant":
                        continue
                    msg = row.get("message") or {}
                    u = msg.get("usage")
                    if not u:
                        continue
                    rid = row.get("requestId") or f"{f.name}:{row.get('uuid')}"
                    reqs[rid] = {
                        "t": ts(row["timestamp"]),
                        "model": msg.get("model", ""),
                        "u": u,
                        "session": sid,
                    }
        except OSError:
            continue
    sessions = defaultdict(list)
    for r in reqs.values():
        if since <= r["t"].date() <= until and "synthetic" not in r["model"]:
            sessions[r["session"]].append(r)
    for rows in sessions.values():
        rows.sort(key=lambda r: r["t"])
    return sessions, compacts


def ctx(u: dict) -> int:
    return (
        u.get("input_tokens", 0)
        + u.get("cache_read_input_tokens", 0)
        + u.get("cache_creation_input_tokens", 0)
    )


def bucket(tokens: int) -> str:
    if tokens < 100_000:
        return "under 100k"
    if tokens < 300_000:
        return "100k to 300k"
    if tokens < 600_000:
        return "300k to 600k"
    return "600k and more"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.home() / ".claude" / "projects"))
    ap.add_argument("--since", default="2026-10-20")
    ap.add_argument("--until", default=date.today().isoformat())
    a = ap.parse_args()
    since, until = date.fromisoformat(a.since), date.fromisoformat(a.until)
    sessions, compacts = load(Path(a.root), since, until)

    returns = []
    n_req = 0
    for sid, rows in sessions.items():
        n_req += len(rows)
        for i in range(1, len(rows)):
            prev, cur = rows[i - 1], rows[i]
            if (cur["t"] - prev["t"]).total_seconds() <= HOUR:
                continue
            j = i + 1
            while j < len(rows) and (rows[j]["t"] - rows[j - 1]["t"]).total_seconds() <= HOUR:
                j += 1
            write_tok = cur["u"].get("cache_creation_input_tokens", 0)
            before = [c for c in compacts[sid] if 0 <= (prev["t"] - c[0]).total_seconds() <= 600]
            during = [c for c in compacts[sid] if prev["t"] < c[0] <= cur["t"]]
            returns.append(
                {
                    "before": ctx(prev["u"]),
                    "write_tok": write_tok,
                    "write_cost": cost(cur["u"], cur["model"])[1],
                    "rebuild": write_tok >= COLD_WRITE,
                    "followed": j - i,  # requests in this visit, the return included
                    "compact_before": bool(before),
                    "compact_during": bool(during),
                    "switch": prev["model"] != cur["model"],
                }
            )

    print(f"window {since} to {until}, main conversations")
    print(f"sessions {len(sessions)}, requests {n_req}, returns after >1h {len(returns)}")
    rb = [r for r in returns if r["rebuild"]]
    total = sum(r["write_cost"] for r in rb)
    print(f"rebuilds {len(rb)}, cache-write cost ${total:,.2f}")

    print("\ncontext before the break   returns  rebuilds  avg write   avg $   total $")
    for b in ("under 100k", "100k to 300k", "300k to 600k", "600k and more"):
        rs = [r for r in returns if bucket(r["before"]) == b]
        rr = [r for r in rs if r["rebuild"]]
        if not rs:
            continue
        aw = sum(r["write_tok"] for r in rr) / len(rr) / 1000 if rr else 0
        ac = sum(r["write_cost"] for r in rr) / len(rr) if rr else 0
        print(
            f"{b:<26} {len(rs):>7} {len(rr):>9} {aw:>9.0f}k {ac:>7.2f} {sum(r['write_cost'] for r in rr):>9.2f}"
        )

    print("\nrequests after the return  rebuilds   total $   $ share")
    edges = [(1, 1, "1"), (2, SHORT_VISIT, f"2 to {SHORT_VISIT}"), (SHORT_VISIT + 1, 20, f"{SHORT_VISIT + 1} to 20"), (21, 100, "21 to 100"), (101, 10**9, "over 100")]
    for lo, hi, label in edges:
        rr = [r for r in rb if lo <= r["followed"] <= hi]
        d = sum(r["write_cost"] for r in rr)
        print(f"{label:<26} {len(rr):>8} {d:>9.2f} {d / total * 100 if total else 0:>8.0f}%")
    fl = sorted(r["followed"] for r in rb)
    if fl:
        print(f"median requests after a rebuild: {fl[len(fl) // 2]}")

    print("\ncompaction around the break   returns  rebuilds  avg write   avg $")
    groups = [
        ("none", lambda r: not r["compact_before"] and not r["compact_during"]),
        ("in the 10 min before", lambda r: r["compact_before"]),
        ("between break and return", lambda r: r["compact_during"]),
    ]
    for label, f in groups:
        rs = [r for r in returns if f(r)]
        rr = [r for r in rs if r["rebuild"]]
        aw = sum(r["write_tok"] for r in rs) / len(rs) / 1000 if rs else 0
        ac = sum(r["write_cost"] for r in rs) / len(rs) if rs else 0
        print(f"{label:<28} {len(rs):>8} {len(rr):>9} {aw:>9.0f}k {ac:>7.2f}")
    # A compaction between the break and the return: did it run while the
    # cache was still warm (under an hour after the last request) or after?
    split = defaultdict(list)
    for sid, rows in sessions.items():
        for i in range(1, len(rows)):
            prev, cur = rows[i - 1], rows[i]
            if (cur["t"] - prev["t"]).total_seconds() <= HOUR:
                continue
            d = [c for c in compacts[sid] if prev["t"] < c[0] <= cur["t"]]
            if not d:
                continue
            when = "cache still warm" if (d[-1][0] - prev["t"]).total_seconds() < HOUR else "cache already cold"
            split[(d[-1][1], when)].append(
                (cur["u"].get("cache_creation_input_tokens", 0), cost(cur["u"], cur["model"])[1])
            )
    print("\ncompaction between break and return   returns  avg write   avg $")
    for (tr, when), v in sorted(split.items(), key=lambda kv: -len(kv[1])):
        print(f"{tr + ', ' + when:<36} {len(v):>8} {sum(x[0] for x in v) / len(v) / 1000:>9.0f}k {sum(x[1] for x in v) / len(v):>7.2f}")
    trig = defaultdict(int)
    pre = defaultdict(list)
    post = defaultdict(list)
    for cs in compacts.values():
        for t, tr, pre_tok, post_tok in cs:
            if since <= t.date() <= until:
                trig[tr] += 1
                if pre_tok:
                    pre[tr].append(pre_tok)
                if post_tok:
                    post[tr].append(post_tok)
    print("\ncontext size when a compaction started (preTokens in the log)")
    print("trigger      n   under 200k  200k-300k  300k-400k  400k-600k  600k+   median   median after")
    for tr, v in sorted(pre.items()):
        v.sort()
        cuts = [200_000, 300_000, 400_000, 600_000]
        counts = [0] * 5
        for x in v:
            counts[sum(x >= c for c in cuts)] += 1
        med_post = sorted(post[tr])[len(post[tr]) // 2] if post[tr] else 0
        print(
            f"{tr:<8} {len(v):>5} {counts[0]:>11} {counts[1]:>10} {counts[2]:>10} {counts[3]:>10} {counts[4]:>6} {v[len(v) // 2] / 1000:>7.0f}k {med_post / 1000:>13.0f}k"
        )
    print("compactions in window by trigger:", dict(trig))
    print("returns with a model switch:", sum(r["switch"] for r in returns))


if __name__ == "__main__":
    main()
