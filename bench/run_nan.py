"""Send the benchmark's requests to nan's qwen4-35b-a3b-decide.

Usage: python bench/run_nan.py [--logs 0,1] [--lengths 2000,8000] [--out results/nan-2026-12-29]
Writes decisions.jsonl (every size, through nan's own /v1/decisions) and systemone.jsonl (up to 30K, through
/v1/systemone with the same body SubQ and Jev get), in the format of run.py, and can resume.
/v1/decisions is the main run because it bills the log shared by a call's questions at the cached price;
/v1/systemone bills it in full once per question.
Calls go one at a time, except the pieces of the 360K logs, which run 4 at once: ignore their latency.
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import client
import generate as g
from run import ROOT, tasks

NAN = {"env": "NAN_API_KEY", "model": "qwen4-35b-a3b-decide"}
client.MODELS["systemone"] = {**NAN, "url": "https://api.nan.builders/v1/systemone"}
client.MODELS["decisions"] = {**NAN, "url": "https://api.nan.builders/v1/decisions"}
CONTEXT_LIMIT = 262_144
CHUNK_WORKERS = 4  # nan allows 5 requests at once


def to_decisions(state, questions):
    out = []
    for name, q in questions.items():
        d = {"name": name, "type": "predicate" if q["type"] == "noul" else q["type"], "instructions": q["instructions"]}
        if q["type"] == "choice":
            d["choices"] = [{"value": v} for v in q["criteria"]]
        if q["type"] == "score":
            d["levels"] = [{"label": v} for v in q["criteria"]]
        out.append(d)
    return {"input": state, "questions": out}


def from_decisions(questions, answers):
    """Answers come back in the order of the questions; rewrite them in the /v1/systemone format."""
    out = {}
    for (name, q), a in zip(questions.items(), answers, strict=True):
        if q["type"] == "noul":
            out[name] = {"type": "noul", "noul": a["probability"]}
        else:
            out[name] = {"type": q["type"], q["type"]: a[q["type"]],
                         "probabilities": {str(p["value"]): p["probability"] for p in a["probabilities"]}}
    return out


def ask(endpoint, state, questions):
    if endpoint == "systemone":
        return client.ask(endpoint, state, questions)
    r = client.ask(endpoint, state, questions, encode=to_decisions)
    if r["ok"]:
        r["answers"] = from_decisions(questions, r["answers"])
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default=",".join(map(str, range(g.LOGS_PER_LENGTH))))
    ap.add_argument("--lengths", default=",".join(map(str, g.LENGTHS)))
    ap.add_argument("--out", default=ROOT / "results/nan-2026-12-29")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    done, files = set(), {}
    for e in ["decisions", "systemone"]:
        path = out / f"{e}.jsonl"
        if path.exists():
            done |= {(e, r["case"], r["task"], r["chunk"]) for r in map(json.loads, path.read_text().splitlines())}
        files[e] = path.open("a")

    serial, pieces, n = [], [], 0
    for length in map(int, args.lengths.split(",")):
        for log_idx in map(int, args.logs.split(",")):
            case = g.build_case(length, log_idx)
            for task, chunk, state, questions in tasks(case):
                if task == "chunked" and length <= CONTEXT_LIMIT:
                    continue  # these logs fit whole
                order = ["decisions", "systemone"] if length <= 30_000 and task == "main" else ["decisions"]
                n += 1
                for e in order if n % 2 else order[::-1]:
                    if (e, case["id"], task, chunk) not in done:
                        (pieces if task == "chunked" else serial).append((e, case, task, chunk, state, questions))

    def call(job):
        e, _, _, _, state, questions = job
        return job, ask(e, state, questions)

    def record(job, r):
        e, case, task, chunk, _, questions = job
        if not r["ok"] and r["error"]["status"] in (401, 402, 403, 429):
            sys.exit(f"stopped at {case['id']} {task}: {r['error']}")  # not recorded, so a rerun retries it
        r.update(case=case["id"], length=case["length"], log=case["log"], task=task, chunk=chunk, model="nan", endpoint=e,
                 n_questions=len(questions), at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        files[e].write(json.dumps(r) + "\n")
        files[e].flush()
        u = r.get("usage", {})
        status = f"{u['input_tokens']} tok, {u.get('input_tokens_details', {}).get('cached_tokens', 0)} cached" if r["ok"] else f"ERROR {r['error']}"
        print(f"{case['id']} {task:<8} {'' if chunk is None else chunk:>2} {e:<9} {r['latency']:6.2f}s {status}", flush=True)

    for job in serial:
        record(*call(job))
    with ThreadPoolExecutor(CHUNK_WORKERS) as pool:
        for job, r in pool.map(call, pieces):
            record(job, r)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
