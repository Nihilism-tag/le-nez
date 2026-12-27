"""Shared units and the JSON transport. Never round values on input."""

import re
from decimal import Decimal as D
from pathlib import Path

import simplejson as json

DATA = Path(__file__).parent / "data"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), use_decimal=True)


def dump(value, **kw):
    return json.dumps(value, use_decimal=True, ensure_ascii=False, allow_nan=False, **kw)


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, D)):
        raise ValueError("expected a number")
    d = D(str(value))
    if not d.is_finite() or (d and not -12 <= d.adjusted() <= 12) or len(d.as_tuple().digits) > 18:
        raise ValueError("invalid number or excessive precision")
    return d


def normalize(obj):
    if isinstance(obj, list):
        return [normalize(v) for v in obj]
    if isinstance(obj, dict):
        return {k: normalize(v) for k, v in obj.items()}
    if isinstance(obj, (float, D)):
        return number(obj)
    if type(obj) is int:
        number(obj)
    return obj


def cas(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{1,6}-[0-9]{2}-[0-9]", value):
        raise ValueError(f"invalid CAS format: {value}")
    digits = value.replace("-", "")
    if sum(i * int(c) for i, c in enumerate(digits[:-1][::-1], 1)) % 10 != int(digits[-1]):
        raise ValueError(f"invalid CAS check digit: {value}")
    return value


def balance(rows):
    if sum(number(row["parts_per_thousand"]) for row in rows) != 1000:
        raise ValueError("工作液份数之和必须严格等于 1000‰")
