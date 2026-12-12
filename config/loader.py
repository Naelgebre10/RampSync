
import math
import yaml

REQUIRED_FIELDS = ("id", "name", "unit", "low", "likely", "high")
NUMBER_FIELDS = ("low", "likely", "high")


def _check_row(row, index):
    """Check one row of the YAML file. Raise ValueError with the row id if bad."""
    if not isinstance(row, dict):
        raise ValueError(f"row {index}: must be a set of fields, got {row!r}")

    # 1. Every field must be present
    missing = [f for f in REQUIRED_FIELDS if f not in row]
    if missing:
        label = row.get("id", f"row {index}")
        raise ValueError(f"{label}: missing field(s) {missing}")

    rid = row["id"]

    # 2. low, likely and high must be real numbers (not True/False, not text)
    for f in NUMBER_FIELDS:
        v = row[f]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"{rid}: '{f}' must be a number, got {v!r}")
        if not math.isfinite(v):
            raise ValueError(f"{rid}: '{f}' must be a finite number, got {v!r}")

    # 3. Order must make sense
    if not row["low"] <= row["likely"] <= row["high"]:
        raise ValueError(
            f"{rid}: need low <= likely <= high, "
            f"got {row['low']}, {row['likely']}, {row['high']}"
        )

    # 4. Percentages must stay between 0 and 100
    if row["unit"] == "percent":
        if row["low"] < 0 or row["high"] > 100:
            raise ValueError(f"{rid}: percent values must be between 0 and 100")


def load_assumptions(path):
    """Read the YAML file and return a dict keyed by assumption id."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict) or "assumptions" not in data:
        raise ValueError("File must contain a top-level 'assumptions' list")

    result = {}
    for index, row in enumerate(data["assumptions"], start=1):
        _check_row(row, index)

        rid = row["id"]
        if rid in result:
            raise ValueError(f"{rid}: duplicate id")

        clean = dict(row)  # copy, so we don't change what we read
        if clean["unit"] == "percent":
            for f in NUMBER_FIELDS:
                clean[f] = clean[f] / 100  # 45 becomes 0.45

        result[rid] = clean

    return result
