import os

import pytest

from src import verify


def s(offset, data):
    return {"offset": offset, "data": data}


@pytest.mark.parametrize(
    "data, uniform",
    [
        (b"", True),
        (b"\x00", True),
        (b"\x00" * 512, True),
        (b"\xff" * 512, True),
        (b"\xaa" * 512, True),
        (b"\x00\x01", False),
        (os.urandom(512), False),
    ],
)
def test_is_uniform(data, uniform):
    assert verify.is_uniform(data) is uniform


# --- block erase: a uniformly erased device passes, residual data fails -------

def test_block_erase_blank_drive_passes():
    # Regression for the empty-SSD false failure: all-zero before AND after.
    before = [s(i * 512, b"\x00" * 512) for i in range(20)]
    after = [s(i * 512, b"\x00" * 512) for i in range(20)]
    result = verify.verify_block_erase(before, after)
    assert result.passed and not result.inconclusive and result.mismatch_count == 0


def test_block_erase_real_data_wiped_to_zeros_passes():
    before = [s(i * 512, os.urandom(512)) for i in range(20)]
    after = [s(i * 512, b"\x00" * 512) for i in range(20)]
    assert verify.verify_block_erase(before, after).passed


def test_block_erase_ff_pattern_passes():
    before = [s(i * 512, os.urandom(512)) for i in range(20)]
    after = [s(i * 512, b"\xff" * 512) for i in range(20)]
    assert verify.verify_block_erase(before, after).passed


def test_block_erase_residual_structured_data_fails():
    before = [s(i * 512, os.urandom(512)) for i in range(20)]
    after = [s(i * 512, b"\x00" * 512) for i in range(19)] + [s(19 * 512, os.urandom(512))]
    result = verify.verify_block_erase(before, after)
    assert not result.passed and result.mismatch_count == 1


def test_block_erase_noop_leaves_real_data_fails():
    data = [os.urandom(512) for _ in range(20)]
    before = [s(i * 512, data[i]) for i in range(20)]
    after = [s(i * 512, data[i]) for i in range(20)]  # command did nothing
    assert not verify.verify_block_erase(before, after).passed


def test_block_erase_no_samples_fails():
    assert not verify.verify_block_erase([], []).passed


# --- crypto erase: before/after change, blank => inconclusive -----------------

def test_crypto_blank_drive_is_inconclusive_not_failure():
    before = [s(i * 512, b"\x00" * 512) for i in range(20)]
    after = [s(i * 512, b"\x00" * 512) for i in range(20)]
    result = verify.verify_crypto_erase(before, after)
    assert result.inconclusive and not result.passed
    assert result.mismatch_count == 0 and "INCONCLUSIVE" in result.note


def test_crypto_uniform_before_is_inconclusive_even_if_changed():
    before = [s(i * 512, b"\xff" * 512) for i in range(20)]
    after = [s(i * 512, os.urandom(512)) for i in range(20)]
    assert verify.verify_crypto_erase(before, after).inconclusive


def test_crypto_informative_changed_passes():
    before = [s(i * 512, os.urandom(512)) for i in range(12)]
    after = [s(i * 512, os.urandom(512)) for i in range(12)]
    result = verify.verify_crypto_erase(before, after)
    assert result.passed and not result.inconclusive


def test_crypto_informative_unchanged_hard_fails():
    data = [os.urandom(512) for _ in range(12)]
    before = [s(i * 512, data[i]) for i in range(12)]
    after = [s(i * 512, data[i]) for i in range(12)]  # genuine no-op on real data
    result = verify.verify_crypto_erase(before, after)
    assert not result.passed and not result.inconclusive and result.mismatch_count == 12


def test_crypto_too_few_informative_is_inconclusive():
    # 3 informative (changed) + 10 uniform: below MIN_INFORMATIVE_SAMPLES.
    before = [s(i * 512, os.urandom(512)) for i in range(3)]
    before += [s((3 + i) * 512, b"\x00" * 512) for i in range(10)]
    after = [s(i * 512, os.urandom(512)) for i in range(3)]
    after += [s((3 + i) * 512, b"\x00" * 512) for i in range(10)]
    result = verify.verify_crypto_erase(before, after)
    assert result.inconclusive and not result.passed


def test_crypto_mismatch_cap():
    n = verify.MAX_RECORDED_MISMATCHES + 10
    data = [os.urandom(512) for _ in range(n)]
    before = [s(i * 512, data[i]) for i in range(n)]
    after = [s(i * 512, data[i]) for i in range(n)]
    result = verify.verify_crypto_erase(before, after)
    assert result.mismatch_count == n
    assert len(result.mismatches) == verify.MAX_RECORDED_MISMATCHES


def test_inconclusive_surfaces_in_summary_and_dict():
    before = [s(i * 512, b"\x00" * 512) for i in range(20)]
    result = verify.verify_crypto_erase(before, list(before))
    assert result.as_dict()["result"] == "Inconclusive"
    assert result.as_dict()["inconclusive"] is True
    assert "INCONCLUSIVE" in result.summary()
