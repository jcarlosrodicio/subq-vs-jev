# SubQ Snap vs Jev

A reproducible test of two decision models, [SubQ Snap](https://docs.subq.ai/) and [Jev](https://docs.typesafe.ai/), on the same questions about a fictional store's event log (4,560 graded answers), from 2K to 360K tokens of context.

**Results page:** https://jcarlosrodicio.github.io/subq-vs-jev/ (English and Spanish)

## What it found (run on 17 December 2026)

| | SubQ Snap 1.3 | Jev 1.16 |
|---|---|---|
| Accuracy, logs up to 30K tokens | 98.1% | 99.4% |
| Accuracy, 256K-token logs read whole | 77.5% | 94.6% |
| Accuracy, 360K-token logs | 77.5% | 87.5% (reading 29K chunks) |
| Calibration error up to 30K (ECE) | 0.008 | 0.013 |
| Calibration error, 64K to 256K | 0.041 | 0.023 |
| Byte-identical output on repeat | 65.0% | 81.7% |
| Answers changed by shuffling options | 0 of 80 | 1 of 80 |
| Median latency, 8K tokens | 0.38 s | 0.25 s |

SubQ reads every log in one call. Jev's default limit is 32K tokens per question; with the opt-in header `TypeSafe-Danger-Zone-Long-Context: true` it reads up to 262K, so logs of 64K to 256K are sent whole. From 64K up Jev also gets the log split into 29K pieces, with its answers combined, which is the only way it can read 360K.

### What changed since October

| Accuracy | Up to 30K | 256K | 360K |
|---|---|---|---|
| Jev 1.13 (13 Oct) | 94.7% | 77.1% (chunked) | 77.1% (chunked) |
| Jev 1.14 (17 Dec) | 96.2% | 75.8% | 79.6% (chunked) |
| Jev 1.16 (17 Dec) | 99.4% | 94.6% | 87.5% (chunked) |
| SubQ Snap Preview (13 Oct) | 93.9% | 62.9% | 58.8% |
| SubQ Snap 1.3 (17 Dec) | 98.1% | 77.5% | 77.5% |

Earlier runs are kept in `results/run-2026-10-10` (SubQ's private beta, 10 logs per size) and `results/run-2026-10-13`. Jev 1.14 and 1.16, run side by side, are in `results/jev-versions-2026-12-17`. Jev 1.16 was run twice on 17 December, and the two runs scored within half a point of each other overall.

### A third model: nan's decide (29 December 2026)

`qwen4-35b-a3b-decide`, hosted by [nan](https://nan.builders/), on the same questions. SubQ and Jev are the 17 December run.

| | nan decide | SubQ Snap 1.3 | Jev 1.16 |
|---|---|---|---|
| Accuracy, logs up to 30K tokens | 89.2% | 98.1% | 99.4% |
| Accuracy, 256K-token logs read whole | 72.1% | 77.5% | 94.6% |
| Accuracy, 360K-token logs | 75.4% (29K chunks) | 77.5% | 87.5% (29K chunks) |
| Calibration error up to 30K (ECE) | 0.067 | 0.008 | 0.013 |
| Byte-identical output on repeat | 0% | 65.0% | 81.7% |
| Answers changed by shuffling options | 16 of 80 | 0 of 80 | 1 of 80 |

These figures use nan's own `/v1/decisions` endpoint. Through `/v1/systemone`, which takes the same body as the other two, it got 91.9% up to 30K. Raw answers are in `results/nan-2026-12-29`.

## How it works

- `bench/generate.py` builds the logs of Kettle & Co., a store that doesn't exist, from a fixed seed. It writes six kinds of question (find, cross-check, count) and their correct answers.
- `tests/test_truth.py` re-derives every answer from the log text alone, so the ground truth doesn't depend on the generator's internals.
- `bench/run.py` sends the same request body, apart from the model name, to both APIs (`POST /v1/systemone`), one at a time, alternating which model goes first. It appends raw responses to `results/raw/answers.jsonl` and can resume.
- `bench/analyze.py` grades everything and writes `site/data/results.json`, which the page reads.
- `bench/run_jev_versions.py` and `bench/compare_jev_versions.py` run and compare Jev versions, and write the page's version table.
- `bench/run_nan.py` and `bench/compare_nan.py` run nan's model (`NAN_API_KEY`), compare it with the main run, and write the page's nan table.
- `docs/diseno-prueba.md` is the design written before the full run, with the changes made after the pilot (in Spanish).

## Reproduce

```sh
python3 -m unittest tests/test_truth.py
export SUBQ_API_KEY=... JEV_API_KEY=...
python3 bench/run.py
python3 bench/analyze.py
python3 bench/compare_jev_versions.py
python3 -m http.server --directory site
```

Python 3.10+ with the standard library only. On macOS with the python.org build, set `SSL_CERT_FILE=/etc/ssl/cert.pem` if HTTPS calls fail certificate checks.

## Caveats

- Both models are pinned (`subq-snap-1.3`, `jev-1.16.0`), but may have changed since the run.
- Latency was measured from Spain over a home connection and includes the network.
- Cost figures use input tokens at list price on 17 December: $0.042 per 1M for Jev (half price until 31 December) and $0.04 for SubQ, from its release notes, although its models page lists Snap 1.3 as free. Neither charges for output.
- 20 logs per size, 40 questions per kind and size. The page shows 95% intervals.

## Disclosure

Independent test, not affiliated with Subquadratic or TypeSafe. SubQ access was free during its preview weekend in October.
