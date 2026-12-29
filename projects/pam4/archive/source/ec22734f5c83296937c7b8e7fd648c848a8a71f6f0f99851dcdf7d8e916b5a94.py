"""Counterfactual b0 reachability and one-dimensional threshold orderings."""

from itertools import groupby
from math import isfinite


PHASES = ("pre", "compare", "plus5", "read")
NODES = ("held_lsb", "sense_output_in_adc_lsb")


def fixed_prefix(rows):
    exact, max1, forced, impossible, upper_misses, repairs = [], [], [], [], [], []
    for row in rows:
        index, base, target = row["conversion"], row["base_code"], row["target"]
        even = base & ~1
        legal = [bit for bit in (0, 1) if abs(even + bit - target) <= 1]
        exact_bit = target - even if even <= target <= even + 1 else None
        exact.append(exact_bit)
        max1.append(legal)
        forced.append(legal[0] if len(legal) == 1 else None)
        if not legal:
            impossible.append(index)
        if exact_bit is None:
            upper_misses.append(index)
        elif base != target:
            repairs.append(index)
    return dict(min_wrong_subject_to_max1=None if impossible else len(upper_misses),
                required_b0_for_exact=exact, allowed_b0_for_max1=max1,
                required_b0_for_max1=forced, b0_first_repair_ids=repairs,
                upper_bits_prevent_exact_ids=upper_misses, max1_impossible_ids=impossible)


def rank_direction(rows, groups, one_above):
    # For a split between groups k-1 and k, lower values are <= threshold.
    # All equal observations move together, including signed floating-point zero.
    bits = [int(one_above)] * len(rows)
    base_bits = [row["base_code"] & 1 for row in rows]
    baseline_bracket = None
    best, best_key, best_wrong = None, None, None
    n_best = n_pass = n_max1 = 0
    for split in range(len(groups) + 1):
        if split:
            for index in groups[split - 1][1]:
                bits[index] = int(not one_above)
        bracket = dict(lower_inclusive=groups[split - 1][0] if split else None,
                       upper_exclusive=groups[split][0] if split < len(groups) else None)
        if bits == base_bits:
            baseline_bracket = bracket
        projected = [(row["base_code"] & ~1) + bit for row, bit in zip(rows, bits)]
        errors = [code - row["target"] for row, code in zip(rows, projected)]
        if max(map(abs, errors)) > 1:
            continue
        n_max1 += 1
        wrong = sum(delta != 0 for delta in errors)
        n_pass += int(wrong <= 6)
        if best_wrong is None or wrong < best_wrong:
            best_wrong, n_best = wrong, 0
        if wrong != best_wrong:
            continue
        n_best += 1
        fixes = [i for i, row in enumerate(rows) if row["base_code"] != row["target"] and not errors[i]]
        losses = [i for i, row in enumerate(rows) if row["base_code"] == row["target"] and errors[i]]
        flips = [i for i, bit in enumerate(bits) if bit != base_bits[i]]
        key = (wrong, len(losses), len(flips), split)
        if best_key is None or key < best_key:
            best_key = key
            best = dict(bracket=bracket, fixed_ids=fixes, regressed_ids=losses, changed_bit_ids=flips,
                        projected_codes=projected)
    return dict(partitions=len(groups) + 1, max1_partitions=n_max1, passing_count_partitions=n_pass,
                baseline_separable=baseline_bracket is not None, baseline_bracket=baseline_bracket,
                best_projected_wrong_at_max1=best_wrong, best_partition_count=n_best, best_witness=best)


def analyze(rows):
    """Project alternate bit 0 only. Conversion-indexed arrays follow the original frame order."""
    rows = sorted(rows, key=lambda row: row["conversion"])
    if [row["conversion"] for row in rows] != list(range(12)):
        raise ValueError("Expected one row for each original conversion")
    for row in rows:
        if any(type(row[k]) is not int or not 0 <= row[k] <= 127 for k in ("base_code", "target")):
            raise ValueError("Invalid 7-bit code")
    rankings = {}
    for phase in PHASES:
        rankings[phase] = {}
        for node in NODES:
            values = [row["phases"][phase][node] for row in rows]
            if any(type(v) not in (int, float) or not isfinite(v) for v in values):
                raise ValueError("Invalid retained voltage")
            groups = [(v, [i for _, i in it]) for v, it in groupby(
                sorted(zip(values, range(len(rows)))), key=lambda item: item[0])]
            rankings[phase][node] = dict(tie_groups=[dict(value=v, ids=ids) for v, ids in groups if len(ids) > 1],
                                         one_above=rank_direction(rows, groups, True),
                                         one_below=rank_direction(rows, groups, False))
    return dict(fixed_prefix=fixed_prefix(rows), rankings=rankings,
                units="Threshold brackets use the retained node voltage divided by the ADC LSB. "
                      "Sense values are output voltages on this scale.",
                interpretation="Each partition projects fixed upper bits with b0=1 above the threshold "
                               "(one_above) or at or below it (one_below). Null bracket endpoints are "
                               "unbounded. Passing-count partitions meet projected wrong and max bounds "
                               "only. Sample ordering does not validate a physical trim, decision time "
                               "or static offset. Later phases may already include regeneration feedback.")
