"""Compare nan's qwen4-35b-a3b-decide with SubQ Snap 1.3 and Jev 1.16 on the same questions.

Usage: python bench/compare_nan.py
SubQ and Jev come from the main run (results/raw, 17 December). nan's metrics come from analyze.py, which gets nan's
answers in Jev's place, so in nan.results.json "jev" and "jev_chunked" mean nan (its prices there are not nan's).
Also writes the site's table (site/data/nan.json).
"""
import json
import subprocess
import sys

import generate as g
from analyze import FAMILIES, ROOT
from compare_jev_versions import graded, mcnemar

DIR = ROOT / "results/nan-2026-12-29"
CREDITS_PER_M, CACHED_CREDITS_PER_M = 12, 1.2


def load(path):
    return [json.loads(l) for l in path.read_text().splitlines()]


def analyze(name, rows):
    raw = DIR / f".{name}.tmp.jsonl"
    raw.write_text("".join(json.dumps(r) + "\n" for r in rows))
    try:
        subprocess.run([sys.executable, ROOT / "bench/analyze.py", "--raw", raw, "--out", DIR / f"{name}.results.json"],
                       check=True, stdout=subprocess.DEVNULL)
    finally:
        raw.unlink()
    return json.loads((DIR / f"{name}.results.json").read_text())


def main():
    main_rows = load(ROOT / "results/raw/answers.jsonl")
    nan_rows, nan_s1 = load(DIR / "decisions.jsonl"), load(DIR / "systemone.jsonl")
    subq = [r for r in main_rows if r["model"] == "subq"]
    res = analyze("nan", [{**r, "model": "jev"} for r in nan_rows] + subq)
    site = json.loads((ROOT / "site/data/results.json").read_text())

    gr = {"nan": graded(nan_rows), "nan systemone": graded(nan_s1), "subq": graded(subq),
          "jev": graded([r for r in main_rows if r["model"] == "jev"])}
    # One result per question: whole where the model read the log whole, pieces where it could not.
    best = {m: {k[1:]: v for mode in ("chunked", "whole") for k, v in d.items() if k[0] == mode} for m, d in gr.items()}

    groups = [("<=30K", lambda f, l: l <= 30_000)]
    groups += [(f"<=30K {fam}", lambda f, l, fam=fam: l <= 30_000 and f == fam) for fam in FAMILIES]
    groups += [(f"{l // 1000}K", lambda f, l2, l=l: l2 == l) for l in g.LENGTHS]
    groups += [(f"64-256K {fam}", lambda f, l, fam=fam: 30_000 < l <= 256_000 and f == fam) for fam in FAMILIES]
    print(f"{'group':<14}{'n':>5}" + "".join(f"{m:>15}" for m in best) + "   nan won/lost, p vs subq | vs jev | vs its /v1/systemone")
    for label, keep in groups:
        keys = [k for k, (_, f, l) in best["nan"].items() if keep(f, l)]
        line = f"{label:<14}{len(keys):>5}"
        for d in best.values():
            have = [d[k][0] for k in keys if k in d]
            line += f"{sum(have) / len(have):>15.1%}" if len(have) == len(keys) else f"{'-':>15}"
        for other in ("subq", "jev", "nan systemone"):
            d = best[other]
            if all(k in d for k in keys):
                won = sum(best["nan"][k][0] and not d[k][0] for k in keys)
                lost = sum(d[k][0] and not best["nan"][k][0] for k in keys)
                line += f"   {won}/{lost}, p={mcnemar(won, lost):.3f}"
        print(line)

    for name, r, s in [("nan", res, "jev"), ("subq", site, "subq"), ("jev", site, "jev")]:
        cal, lat = r["calibration"], {l["length"] // 1000: (l["p50"], l["p95"]) for l in r["latency"] if l["series"] == s}
        print(f"\n{name}: ECE <=30K {cal['shared'][s]['ece']}, 64-256K {cal['long'][s]['ece']} (mean confidence"
              f" {cal['shared'][s]['mean_conf']}, {cal['long'][s]['mean_conf']})")
        print("  automation at <=5% error", r["automation"]["shared"][s],
              {a["length"] // 1000: (a["coverage"], a["error"]) for a in r["automation"]["by_length"] if a["series"] == s})
        print("  latency p50, p95", lat)
        print("  robustness", r["robustness"][s])
    print("\nnan errors", res["errors"], "| versions", {r["model_version"] for r in nan_rows + nan_s1 if r["ok"]})

    print("\ncredits per 1,000 decisions, from the usage /v1/decisions returned")
    total = 0
    for length in g.LENGTHS:
        rows = [r for r in nan_rows if r["ok"] and r["length"] == length and r["task"] in ("main", "chunked")]
        credits = 0
        for r in rows:
            cached = r["usage"]["input_tokens_details"]["cached_tokens"]
            credits += ((r["usage"]["input_tokens"] - cached) * CREDITS_PER_M + cached * CACHED_CREDITS_PER_M) / 1e6
        total += credits
        print(f"  {length // 1000}K: {credits / (g.LOGS_PER_LENGTH * 12) * 1000:.2f}")
    print(f"  all: {total:.0f} credits")

    table = {}
    for name, r, s in [("nan", res, "jev"), ("subq", site, "subq"), ("jev", site, "jev")]:
        acc = {(b["series"], b["length"]): b["acc"] for b in r["by_length"]}
        p50 = {(l["series"], l["length"]): l["p50"] for l in r["latency"]}
        table[name] = {"short": r["head_to_head"][s]["overall"]["acc"], "a1": r["head_to_head"][s]["families"]["A1"]["acc"],
                       "k64": acc[(s, 64_000)], "k128": acc[(s, 128_000)], "k256": acc[(s, 256_000)],
                       "k360": acc.get((s, 360_000), acc.get((s + "_chunked", 360_000))), "k360_chunked": (s, 360_000) not in acc,
                       "ece": r["calibration"]["shared"][s]["ece"], "shuffle": r["robustness"][s]["option_shuffle_flip_rate"],
                       "identical": r["robustness"][s]["repeat_identical_rate"], "same": r["robustness"][s]["repeat_same_answer_rate"],
                       "p50_8k": p50[(s, 8_000)], "p50_256k": p50[(s, 256_000)]}
    short = [c for c, _, l in best["nan systemone"].values() if l <= 30_000]
    table["nan"]["short_systemone"] = round(sum(short) / len(short), 6)
    table["date"] = max(r["at"] for r in nan_rows)
    (ROOT / "site/data/nan.json").write_text(json.dumps(table, indent=1))


if __name__ == "__main__":
    main()
