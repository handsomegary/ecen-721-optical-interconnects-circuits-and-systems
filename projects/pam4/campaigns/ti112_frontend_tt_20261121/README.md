# 112 GS/s TI-ADC integration, stage 1: 8×8 loaded front end driving the physical SAR7 (2026-11-21)

This is the first integration step after the SAR7 slice passed TT ([b0 equal-load check](../sar7_b0_balanced_tt_20261121/)). It keeps the 8×8 architecture of the 11/16 plan and freezes the passing slice (case 3, b0 drains 8/2 aF).

**Timing.**
- Bank apertures are 8.929 ps apart. Each bank samples every 71.429 ps, and each SAR gets one sample every 571.429 ps.
- The sample index is n = 64q + 8j + k.

**Hardware.**
- 8 physical primary sampling-switch groups and 8 r5 CML buffers.
- One complete SAR7. The other 63 paths are switch/capacitor substitute loads.

**Cases.** 12 cases = 4 hardware groups × 3 input histories (plateau, alternate, multilevel).
- The hardware groups are source resistance R50 / R1 (50 Ω / 1 Ω) × hold capacitance C5 / C10.
- A group passes only if all three histories pass the source and handoff voltage checks, the aperture-edge checks and the original 12-code SAR7 gate.

**Run.** Array 769923, 6 lanes × 2 cases each.
- Every element COMPLETED 0:0 in 1:03–1:05.
- Spectre classic: 0 errors, 1861–1937 s per case, peak RSS ≤ 282 MiB.

**Result: STOP, 0 of 4 groups pass** (`stage_frontend_pass = false`; `full_112gs_adc_pass` is not measured yet).
- **Clock and source pass.**
  - 763/763 primary clock edges land 8.928571 ps apart, with no bank-order errors.
  - The selected edges are within 0.000 ps of target.
  - The ideal source at the primary aperture is 0.00 LSB from target.
- **First failure is the CML → SAR handoff.**
  - Handoff error is proportional to (target − 63.5). That makes the differential gain about 0.36 (positive full scale) to 0.47 (negative full scale): compression or missing gain, not timing.
  - Handoff common mode sits at +79–80 mV (limit ±10 mV) in all 12 cases, whatever the source resistance, hold capacitor or history. It is a fixed CML output offset.
  - Registered codes collapse into 64–79 and 31–54. Only near-mid-scale conversions (targets 64 and 65) pass.
- **Second mechanism is history memory at the hold node.**
  - With R50, the eight switched loads cause history-dependent droop: bus error up to 25.9/30.6 LSB on the alternate history (C5/C10).
  - R1 removes the bus droop (≤ 0.61 LSB). The primary hold node still remembers history (alternate 10.2/19.8 LSB, C10 worse), which looks like too little acquisition time.

| group | histories (cases) | raw bits resolved | wrong (registered) | max err (LSB) | handoff diff / CM |
| --- | --- | --- | --- | --- | --- |
| R50_C5 | 0 / 1 / 2 | 76 / 74 / 79 of 84 | 10 / 11 / 10 | 48 / 64 / 48 | fail / fail |
| R50_C10 | 3 / 4 / 5 | 77 / 80 / 78 | 10 / 11 / 10 | 49 / 64 / 49 | fail / fail |
| R1_C5 | 6 / 7 / 8 | 76 / 78 / 76 | 10 / 9 / 9 | 47 / 49 / 47 | fail / fail |
| R1_C10 | 9 / 10 / 11 | 77 / 75 / 75 | 10 / 9 / 9 | 48 / 26 / 22 | fail / fail |

**Next.** The next step is fixing the CML handoff gain and common mode, then the hold-node memory. The guide says to use the saved per-slot measurements first and not to rerun waveforms that already exist.

**Records.**
- Report SHA-256 `63f93e6dada2845c8428c052898e2a22efd9d795c954f5a928d45434a3865aa6`.
- RAW was retired per case (1518.7 MiB freed). Every case has a retirement and cleanup receipt.

`package/` holds the Codex source. `results/` holds the per-case measurements, receipts and run status, with SHA256SUMS. `prompts/` holds the executor reply.
