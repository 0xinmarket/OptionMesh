"""Independent scalar reference for the selection contract, including the audit's 177 cases."""
from bisect import bisect_left
from collections import defaultdict
from math import isfinite
from statistics import median

import numpy as np
import pandas as pd
import pytest

from app.services.volatility import _delta_iv_selection


def scalar_selection(frame, target=.25):
    if not {"delta", "mark_iv"}.issubset(frame) or not isfinite(target):
        return None
    groups = defaultdict(list)
    for delta, iv in zip(frame.delta, frame.mark_iv):
        try:
            delta, iv = abs(float(delta)), float(iv)
        except (TypeError, ValueError):
            continue
        if isfinite(delta) and isfinite(iv) and delta <= 1 and 0 < iv < 500:
            groups[delta].append(iv)
    if not groups:
        return None
    xs = sorted(groups)
    if xs[0] <= target <= xs[-1]:
        position = bisect_left(xs, target)
        exact = xs[position] == target
        used = [xs[position]] if exact else [xs[position - 1], xs[position]]
        value = median(groups[used[0]])
        if not exact:
            value += (median(groups[used[1]]) - value) * (target - used[0]) / (used[1] - used[0])
        method = "EXACT_25_DELTA" if exact else "INTERPOLATED_25_DELTA"
    else:
        nearest = min(xs, key=lambda x: abs(x - target))
        if abs(nearest - target) > .05:
            return None
        used, value, method = [nearest], median(groups[nearest]), "APPROXIMATE_25_DELTA"
    return {"iv": value, "target_abs_delta": target, "method": method, "abs_deltas": used}


def audit_cases():
    rng = np.random.default_rng(11109)
    for n in [0, 1, 10, 100, 1000]:
        for target in [0., .25, .5, 1., np.nan, -.1, 1.1]:
            frame = pd.DataFrame({
                "delta": rng.choice([-.25, -.1, .1, .2, .25, .5, .8, 1., 1.1, np.nan, np.inf], n),
                "mark_iv": rng.choice([0., 20., 40., 60., 100., 499.999, 500., -1., np.nan, np.inf], n),
            })
            yield frame, target
            yield frame.iloc[::-1], target
    for pairs, target in [([(.2, 40.)], .25), ([(.3, 40.)], .25), ([(.1999999, 40.)], .25),
                          ([(.25, 40.), (.25, 60.)], .25), ([(.2, 40.), (.3, 80.)], .25),
                          ([(.25000001, 40.)], .25)]:
        yield pd.DataFrame(pairs, columns=["delta", "mark_iv"]), target
    yield pd.DataFrame(), .25
    for _ in range(100):
        delta, iv = rng.uniform(-1.2, 1.2, 100), rng.uniform(-10., 510., 100)
        delta[::7], delta[::11], iv[::13] = .333, np.nan, np.nan
        yield pd.DataFrame({"delta": delta, "mark_iv": iv}), float(rng.uniform(-.05, 1.05))


def test_original_177_audit_cases_against_scalar_reference():
    cases = list(audit_cases())
    assert len(cases) == 177
    for frame, target in cases:
        expected, actual = scalar_selection(frame, target), _delta_iv_selection(frame, target)
        assert (expected is None) == (actual is None)
        if expected is not None:
            assert actual["method"] == expected["method"]
            assert actual["abs_deltas"] == expected["abs_deltas"]
            assert actual["target_abs_delta"] == expected["target_abs_delta"]
            np.testing.assert_allclose(actual["iv"], expected["iv"], rtol=1e-12, atol=1e-10)


@pytest.mark.parametrize("dtype", ["object", "Float64"])
def test_missing_values_and_duplicate_indices_are_not_mutated(dtype):
    frame = pd.DataFrame({"delta": pd.Series([-.25, pd.NA, .25, .25], dtype=dtype),
                          "mark_iv": pd.Series([40., 70., 60., 80.], dtype=dtype)})
    frame.index = [1, 1, 2, 2]
    before = frame.copy(deep=True)
    assert _delta_iv_selection(frame) == {"iv": 60., "target_abs_delta": .25,
                                         "method": "EXACT_25_DELTA", "abs_deltas": [.25]}
    pd.testing.assert_frame_equal(frame, before)


def test_numeric_strings_are_coerced_and_invalid_values_do_not_enter_the_curve():
    frame = pd.DataFrame({"delta": ["-.2", ".3", "bad", .25, .25, np.inf],
                          "mark_iv": ["40", "80", 60, 500, 0, 100]})
    assert _delta_iv_selection(frame) == {"iv": 60., "target_abs_delta": .25,
                                         "method": "INTERPOLATED_25_DELTA", "abs_deltas": [.2, .3]}
