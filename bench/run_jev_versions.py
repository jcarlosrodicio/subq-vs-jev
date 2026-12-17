"""Send the benchmark's requests to several pinned Jev versions, one at a time, alternating which goes first.

Usage: python bench/run_jev_versions.py [--logs 0,1] [--out results/jev-versions-2026-12-17]
Writes one <version>.jsonl per version in the format of run.py (model="jev"), and can resume.
Logs above Jev's default window are also sent whole, with the opt-in 262K long-context header.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import generate as g
from client import MODELS, ask
from run import JEV_LIMIT, ROOT, tasks

VERSIONS = ["jev-1.14.0", "jev-1.16.0"]
for v in VERSIONS:
    MODELS[v] = {**MODELS["jev"], "model": v}
    MODELS[v + "-long"] = {**MODELS[v], "headers": {"TypeSafe-Danger-Zone-Long-Context": "true"}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default=",".join(map(str, range(g.LOGS_PER_LENGTH))))
    ap.add_argument("--out", default=ROOT / "results/jev-versions-2026-12-17")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    done, files = set(), {}
    for v in VERSIONS:
        path = out / f"{v}.jsonl"
        if path.exists():
            done |= {(v, r["case"], r["task"], r["chunk"]) for r in map(json.loads, path.read_text().splitlines())}
        files[v] = path.open("a")

    n = 0
    for length in g.LENGTHS:
        for log_idx in map(int, args.logs.split(",")):
            case = g.build_case(length, log_idx)
            for task, chunk, state, questions in tasks(case):
                order = VERSIONS if n % 2 == 0 else VERSIONS[::-1]
                n += 1
                long_context = task == "main" and length > JEV_LIMIT
                for v in order:
                    if (v, case["id"], task, chunk) in done:
                        continue
                    r = ask(v + "-long" if long_context else v, state, questions)
                    r.update(case=case["id"], length=length, log=log_idx, task=task, chunk=chunk, model="jev",
                             long_context=long_context, n_questions=len(questions),
                             at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                    files[v].write(json.dumps(r) + "\n")
                    files[v].flush()
                    status = f"{r['usage']['input_tokens']} tok" if r["ok"] else f"ERROR {r['error']['body'][:120]}"
                    print(f"{case['id']} {task:<8} {'' if chunk is None else chunk:>2} {v} {r['latency']:6.2f}s {status}", flush=True)


if __name__ == "__main__":
    main()
