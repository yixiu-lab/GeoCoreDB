"""Safe tagged scalar/tuple codec for index keys and record identifiers."""

import math


def encode(value):
    if isinstance(value, tuple):
        return {"tuple": [encode(v) for v in value]}
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Index snapshots support finite scalar and tuple values only")


def decode(value):
    if isinstance(value, dict) and set(value) == {"tuple"} and isinstance(value["tuple"], list):
        return tuple(decode(v) for v in value["tuple"])
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError("Invalid index snapshot value")
