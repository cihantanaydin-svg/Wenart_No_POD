"""Sigma schedule tests, lifted from v1 tests/test_polish_parts.py (numpy replication of the diffusers 0.40.0
scheduler maths, shift 3)."""
import numpy as np
import pytest

from wenart2.paint import schedule as S


def test_default_sigmas_match_torch_linspace_for_8_steps():
    assert S.default_sigmas(8) == [1.0, 0.875, 0.75, 0.625, 0.5, 0.375, 0.25, 0.125]
    assert S.default_sigmas(1) == [1.0]
    nine = S.default_sigmas(9)
    assert len(nine) == 9 and nine[0] == 1.0 and abs(nine[-1] - 1 / 9) < 1e-7
    assert all(a > b for a, b in zip(nine, nine[1:]))
    with pytest.raises(ValueError):
        S.default_sigmas(0)


def test_shifted_schedule_of_8_steps_with_shift_3():
    shifted = S.shift_sigmas(S.default_sigmas(8), 3.0)
    expected = [1.0, 0.9545, 0.9, 0.8333, 0.75, 0.6429, 0.5, 0.3]
    assert np.allclose(shifted, expected, atol=5e-5)
    # The scheduler appends the terminal sigma 0 (a target, not a forward).
    assert S.scheduler_sigmas([0.25, 0.125]) == pytest.approx([0.5, 0.3, 0.0], abs=1e-6)
    # N = 9 (research table) for comparison.
    nine = S.shift_sigmas(S.default_sigmas(9))
    assert np.allclose(nine, [1.0, 0.96, 0.913, 0.8571, 0.7895, 0.7059, 0.6, 0.4615, 0.2727], atol=5e-4)


@pytest.mark.parametrize("strength, steps_run, sigma_start", [
    (0.125, 1, 0.30), (0.25, 2, 0.50), (0.375, 3, 0.643), (0.5, 4, 0.75),   # §3.2 table (shift 3)
    (0.75, 6, 0.90),                                                         # presumed_bad
    (0.3, 3, 0.643), (0.15, 2, 0.50), (1.0, 8, 1.0),
])
def test_sigma_tail_and_sigma0(strength, steps_run, sigma_start):
    tail = S.sigma_tail(8, strength)
    assert len(tail) == steps_run
    assert tail == S.default_sigmas(8)[8 - steps_run:]          # the tail of the default sigmas
    assert S.sigma0(tail) == pytest.approx(sigma_start, abs=5e-4)
    sch = S.schedule(8, strength)
    assert sch["forwards"] == steps_run and sch["t_start"] == 8 - steps_run
    assert sch["sigma0"] == pytest.approx(sigma_start, abs=5e-4) and sch["shift"] == 3.0
    assert sch["shifted"][0] == sch["sigma0"]


def test_sigma_tail_errors():
    with pytest.raises(ValueError):
        S.sigma_tail(8, 0.0)          # no step left
    with pytest.raises(ValueError):
        S.t_start(8, 1.5)
    with pytest.raises(ValueError):
        S.sigma0([])


def test_t_start_equals_diffusers_get_timesteps_formula():
    for n in (4, 8, 12, 16):
        for strength in np.linspace(0.05, 1.0, 20):
            init = min(n * strength, n)
            assert S.t_start(n, strength) == int(max(n - init, 0))
