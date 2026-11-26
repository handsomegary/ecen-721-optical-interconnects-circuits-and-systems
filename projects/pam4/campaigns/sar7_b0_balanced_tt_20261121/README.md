# SAR7 b0 equal-load physical TT check, the first full 12-code TT pass (2026-11-21)

This is the 7-bit SAR slice at 1.75 GS/s, schematic level, TT / 25 °C / 0.9 V. It is the first candidate to pass the full 12-code TT check under the original criteria.

**Why this package.** Two earlier runs both ended at wrong 7/12, max 1 LSB, with the same error vector:
- full validation of the five best candidates from the three-day search;
- the remaining 364-candidate pool.

The failing codes were conv8 (42 read as 43) and conv10 (126 read as 127), plus five ±1 LSB codes. A transfer audit showed that moving 0.05 fF between the two drains of the b0 comparator flips all 12 b0 decisions. This package keeps the added b0 drain load at 10 aF total and splits it five ways.

- Array 769731, cases 0–4, about 6 minutes each, all COMPLETED 0:0. The paired control (no added load) is job 769722.
- The added 10 aF common-mode load by itself (case 0, 5/5) changes nothing: its codes and upper six bits match the control.

| case | b0 drains A/B (aF) | wrong | max err | raw bits | result |
| --- | --- | --- | --- | --- | --- |
| control | – | 7 | 1 | 84/84 | fail (wrong_code_limit) |
| c0 | 5/5 | 7 | 1 | 84/84 | fail, same codes as control |
| c1 | 6/4 | 6* | 1 | 83/84 | fail, conv8 comparator code unresolved |
| c2 | 4/6 | 5* | 1 | 82/84 | fail, conv6/7 unresolved |
| **c3** | **8/2** | **5** | **1** | **84/84** | **pass** |
| c4 | 2/8 | 7 | 2 | 84/84 | fail (max, wrong) |

\* counted only over the resolved codes.

**Winner, case 3.** Codes `64 0 127 31 95 64 64 86 42 0 126 64` against the targets `64 0 127 31 96 63 65 85 42 1 126 64`.
- conv8 and conv10 are fixed, and no new wrong code appears. The remaining errors are conv4 −1, conv5 +1, conv6 −1, conv7 +1 and conv9 −1 LSB.
- All six original gate checks are true:

| gate check | result | limit |
| --- | --- | --- |
| raw bits resolved | 84/84 | all |
| comparator vs registered codes | 12/12 | all agree |
| max abs code error | 1 LSB | ≤ 1 |
| wrong codes | 5/12 | ≤ 6 |
| 565 ps physical read windows | 12/12 | all valid |
| active and readout common modes | 12/12 | within 10 mV |

- Receipt SHA-256: case-3 phase receipt `b1e9069c95dfaccf4b7b55ac02bd58614ed1a4f7a17ee8307a69acdc1bdd3b0a`, SUCCESS `2eaa3f2a41e16d3426fe1aa7ba01a4889a04e8101355026f1d35269febc9a398`, report `2b9922bbd63065bd8a06dfaed5ff0fe5dce5b52936f997e890b8da399669704d`.

**Scope and caveat.** This is a schematic-level TT pass only, which is the project goal; PVT is out of scope. The fix is a 6 aF asymmetric trim on b0, and b0 is very sensitive to it (a 50 aF swap flips every b0 decision). It would not survive layout parasitics or corners without a real offset-calibration scheme.

`package/` holds the Codex source. `results/` holds the report, SUCCESS and the case-3 receipts, with SHA256SUMS. The package retired its RAW waveforms after measurement, so every case has a cleanup receipt and no waveforms remain. `prompts/` holds the executor reply.
