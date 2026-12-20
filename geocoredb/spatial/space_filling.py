"""Reversible 2D Morton(Z) and Hilbert encodings, as covered in the course.

Integer grid coordinates only; these keys can be stored in the existing B+
index. A 2D window is NOT generally one contiguous key interval. This module
does not change SQL planning or claim an automatic spatial range index.
"""


def _bits(bits):
    if type(bits) is not int or not 1 <= bits <= 31:
        raise ValueError("bits must be an integer in 1..31")
    return 1 << bits


def _point(x, y, bits):
    size = _bits(bits)
    if any(type(v) is not int or not 0 <= v < size for v in (x, y)):
        raise ValueError("Coordinates must be integers inside the grid")
    return size


def _key(key, bits):
    size = _bits(bits)
    if type(key) is not int or not 0 <= key < size * size:
        raise ValueError("Key outside the grid's encoding range")
    return size


def morton_encode(x, y, bits=16):
    _point(x, y, bits)
    return sum(((x >> i) & 1) << (2 * i) | ((y >> i) & 1) << (2 * i + 1) for i in range(bits))


def morton_decode(key, bits=16):
    _key(key, bits)
    return (
        sum(((key >> (2 * i)) & 1) << i for i in range(bits)),
        sum(((key >> (2 * i + 1)) & 1) << i for i in range(bits)),
    )


def _rotate(size, x, y, rx, ry):
    if not ry:
        if rx:
            x, y = size - 1 - x, size - 1 - y
        x, y = y, x
    return x, y


def hilbert_encode(x, y, bits=16):
    size = _point(x, y, bits)
    result, step = 0, size // 2
    while step:
        rx, ry = int(bool(x & step)), int(bool(y & step))
        result += step * step * ((3 * rx) ^ ry)
        x, y = _rotate(step, x, y, rx, ry)
        step //= 2
    return result


def hilbert_decode(key, bits=16):
    size = _key(key, bits)
    x, y, step = 0, 0, 1
    while step < size:
        rx, ry = 1 & (key // 2), 1 & (key ^ (key // 2))
        x, y = _rotate(step, x, y, rx, ry)
        x, y = x + step * rx, y + step * ry
        key //= 4
        step *= 2
    return x, y
