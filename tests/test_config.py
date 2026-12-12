# tests/test_config.py
import pytest
from config.loader import load_assumptions


def write(tmp_path, text):
    p = tmp_path / "a.yaml"
    p.write_text(text, encoding="utf-8")
    return p


GOOD = """
assumptions:
  - {id: A1, name: unload_time, unit: min, low: 8, likely: 14, high: 28}
  - {id: A10, name: remote_share, unit: percent, low: 30, likely: 45, high: 60}
  - {id: A11, name: arrival_delay, unit: min, low: -5, likely: 4, high: 35}
"""


def test_valid_file_loads_and_is_keyed_by_id(tmp_path):
    cfg = load_assumptions(write(tmp_path, GOOD))
    assert set(cfg) == {"A1", "A10", "A11"}
    assert cfg["A1"]["likely"] == 14


def test_percent_values_are_converted_to_fractions(tmp_path):
    cfg = load_assumptions(write(tmp_path, GOOD))
    assert cfg["A10"]["low"] == pytest.approx(0.30)
    assert cfg["A10"]["likely"] == pytest.approx(0.45)
    assert cfg["A10"]["high"] == pytest.approx(0.60)


def test_non_percent_values_are_not_converted(tmp_path):
    cfg = load_assumptions(write(tmp_path, GOOD))
    assert cfg["A1"]["high"] == 28


def test_negative_delays_are_allowed(tmp_path):
    cfg = load_assumptions(write(tmp_path, GOOD))
    assert cfg["A11"]["low"] == -5


def test_low_above_likely_raises_and_names_the_row(tmp_path):
    bad = GOOD.replace("low: 8, likely: 14", "low: 20, likely: 14")
    with pytest.raises(ValueError, match="A1"):
        load_assumptions(write(tmp_path, bad))


def test_likely_above_high_raises(tmp_path):
    bad = GOOD.replace("likely: 14, high: 28", "likely: 30, high: 28")
    with pytest.raises(ValueError, match="A1"):
        load_assumptions(write(tmp_path, bad))


def test_missing_field_raises_and_names_the_row(tmp_path):
    bad = GOOD.replace(", likely: 14", "")
    with pytest.raises(ValueError, match="A1"):
        load_assumptions(write(tmp_path, bad))


def test_duplicate_id_raises(tmp_path):
    bad = GOOD + "  - {id: A1, name: again, unit: min, low: 1, likely: 2, high: 3}\n"
    with pytest.raises(ValueError, match="A1"):
        load_assumptions(write(tmp_path, bad))


def test_boolean_value_raises(tmp_path):
    bad = GOOD.replace("likely: 14", "likely: true")
    with pytest.raises(ValueError, match="A1"):
        load_assumptions(write(tmp_path, bad))


def test_string_value_raises(tmp_path):
    bad = GOOD.replace("likely: 14", 'likely: "14"')
    with pytest.raises(ValueError, match="A1"):
        load_assumptions(write(tmp_path, bad))


def test_percent_above_100_raises(tmp_path):
    bad = GOOD.replace("high: 60", "high: 140")
    with pytest.raises(ValueError, match="A10"):
        load_assumptions(write(tmp_path, bad))


def test_real_assumptions_file_is_valid():
    cfg = load_assumptions("config/assumptions.yaml")
    assert len(cfg) == 24
    assert "A5a" in cfg and "A5c" in cfg
    for row in cfg.values():
        assert row["low"] <= row["likely"] <= row["high"]