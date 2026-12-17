"""Compare versions on the same requests: run analyze.py per Jev version, then test the paired differences.

Usage: python bench/compare_jev_versions.py
Jev 1.13 and SubQ come from the 13 October run; 1.14 and 1.16 from results/jev-versions-2026-12-17.
Writes one <version>.results.json per version (same format as the site's), prints the comparison and writes
the table of versions on the site, where Jev 1.16 and SubQ Snap 1.3 come from the main run (site/data/results.json).
"""
import json
import math
import subprocess
import sys
from collections import defaultdict

import generate as g
from analyze import FAMILIES, ROOT, combine_chunks, grade

DIR = ROOT / "results/jev-versions-2026-12-17"
OLD = [json.loads(l) for l in (ROOT / "results/run-2026-10-13/answers.jsonl").read_text().splitlines()]
SUBQ = [r for r in OLD if r["model"] == "subq"]
RAW = {"1.13": [r for r in OLD if r["model"] == "jev"],
       "1.14": [json.loads(l) for l in (DIR / "jev-1.14.0.jsonl").read_text().splitlines()],
       "1.16": [json.loads(l) for l in (DIR / "jev-1.16.0.jsonl").read_text().splitlines()]}
CASES = {r["case"]: g.build_case(r["length"], r["log"]) for r in OLD}


def graded(rows):
    """{(mode, case, question): (correct, family, length)}, with mode whole or chunked."""
    out, parts = {}, defaultdict(list)
    for r in rows:
        if not r["ok"]:
            continue
        if r["task"] == "main":
            parts[("whole", r["case"])] = [r]
        elif r["task"] == "chunked":
            parts[("chunked", r["case"])].append(r)
    for (mode, cid), rs in parts.items():
        case = CASES[cid]
        for name, q in case["questions"].items():
            a = combine_chunks(q, [r["answers"][name] for r in rs])
            t = case["truth"][name]
            out[(mode, cid, name)] = (grade(q, t["answer"], a)[0], t["family"], case["length"])
    return out


def mcnemar(better, worse):
    """Exact two-sided p-value for paired wins and losses."""
    n, k = better + worse, min(better, worse)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def main():
    for v, rows in RAW.items():
        raw = DIR / f".{v}.tmp.jsonl"
        raw.write_text("".join(json.dumps(r) + "\n" for r in rows + SUBQ))
        try:
            subprocess.run([sys.executable, ROOT / "bench/analyze.py", "--raw", raw, "--out", DIR / f"jev-{v}.results.json"],
                           check=True, stdout=subprocess.DEVNULL)
        finally:
            raw.unlink()

    res = {v: json.loads((DIR / f"jev-{v}.results.json").read_text()) for v in RAW}
    gr = {v: graded(rows) for v, rows in RAW.items()}

    groups = [("<=30K", "whole", lambda f, l: l <= 30_000)]
    groups += [(f"<=30K {fam}", "whole", lambda f, l, fam=fam: l <= 30_000 and f == fam) for fam in FAMILIES]
    groups += [(f"{l // 1000}K", "whole", lambda f, l2, l=l: l2 == l) for l in g.LENGTHS if l < 360_000]
    groups += [(f"64-256K {fam}", "whole", lambda f, l, fam=fam: 30_000 < l and f == fam) for fam in FAMILIES]
    groups += [(f"{l // 1000}K", "chunked", lambda f, l2, l=l: l2 == l) for l in g.LENGTHS if l > 30_000]
    print(f"{'group':<14}{'mode':<9}{'n':>5}" + "".join(f"{v:>8}" for v in gr) + "   1.16 vs 1.14: won/lost, p")
    for label, mode, keep in groups:
        acc = {v: [c for (m, _, _), (c, f, l) in d.items() if m == mode and keep(f, l)] for v, d in gr.items()}
        keys = [k for k, (_, f, l) in gr["1.16"].items() if k[0] == mode and keep(f, l) and k in gr["1.14"]]
        won = sum(gr["1.16"][k][0] and not gr["1.14"][k][0] for k in keys)
        lost = sum(gr["1.14"][k][0] and not gr["1.16"][k][0] for k in keys)
        print(f"{label:<14}{mode:<9}{len(keys):>5}" + "".join(f"{sum(a) / len(a):>8.1%}" if a else f"{'-':>8}" for a in acc.values())
              + f"   {won}/{lost}, p={mcnemar(won, lost):.3f}")

    for v, r in res.items():
        cal = r["calibration"]
        lat = {(l["series"], l["length"]): l["p50"] for l in r["latency"]}
        print(f"\n{v} ECE <=30K {cal['shared']['jev']['ece']} Brier {cal['shared']['jev']['brier']} | chunked ECE {cal['long']['jev_chunked']['ece']}"
              f" Brier {cal['long']['jev_chunked']['brier']} | automation <=30K {r['automation']['shared']['jev']}")
        print("  p50 whole", {l // 1000: lat[("jev", l)] for l in g.LENGTHS if ("jev", l) in lat})
        print("  automation by length", {(a["series"], a["length"] // 1000): (a["coverage"], a["error"]) for a in r["automation"]["by_length"] if a["series"] != "subq"})
        print("  robustness", r["robustness"]["jev"])
        print("  errors", r["errors"])


    main_run = json.loads((ROOT / "site/data/results.json").read_text())
    table = []
    for name, model, r in [("Jev 1.13", "jev", res["1.13"]), ("Jev 1.14", "jev", res["1.14"]), ("Jev 1.16", "jev", main_run),
                           ("SubQ Snap Preview", "subq", res["1.13"]), ("SubQ Snap 1.3", "subq", main_run)]:
        acc = {(b["series"], b["length"]): b["acc"] for b in r["by_length"]}
        cells = {}
        for key, length in [("k256", 256_000), ("k360", 360_000)]:
            chunked = (model, length) not in acc
            cells[key] = {"acc": acc[("jev_chunked" if chunked else model, length)], "chunked": chunked}
        table.append({"name": name, "model": model, "date": r["meta"]["last_call"],
                      "short": {"acc": r["head_to_head"][model]["overall"]["acc"]}, **cells})
    (ROOT / "site/data/versions.json").write_text(json.dumps(table, indent=1))


if __name__ == "__main__":
    main()
