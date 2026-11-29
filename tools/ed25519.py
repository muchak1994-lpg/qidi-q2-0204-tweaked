#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 Tweaked) - with Claude (Anthropic)
"""Ed25519 signatures (RFC 8032) in plain Python 3.9, standard library only.

Why own code: the printer has no `cryptography` package and the update check must run there. One verification takes
well under a second, which is plenty for a manifest of a few kilobytes. This is the reference algorithm of the RFC
(not constant time): signing happens on the owner's PC, the printer only verifies, and the tests use the RFC's
own test vectors.
"""
import hashlib

P = 2 ** 255 - 19
Q = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)


def _inv(x):
    return pow(x, P - 2, P)


def _recover_x(y, sign):
    if y >= P:
        return None
    x2 = (y * y - 1) * _inv(D * y * y + 1) % P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P != 0:
        x = x * I % P
    if (x * x - x2) % P != 0:
        return None
    if (x & 1) != sign:
        x = P - x
    return x


_GY = 4 * _inv(5) % P
_GX = _recover_x(_GY, 0)
G = (_GX, _GY, 1, _GX * _GY % P)


def _add(a, b):
    a1, a2, a3, a4 = a
    b1, b2, b3, b4 = b
    A, B = (a2 - a1) * (b2 - b1) % P, (a2 + a1) * (b2 + b1) % P
    C, Dd = 2 * a4 * b4 * D % P, 2 * a3 * b3 % P
    E, F, Gg, H = B - A, Dd - C, Dd + C, B + A
    return (E * F % P, Gg * H % P, F * Gg % P, E * H % P)


def _mul(s, point):
    result = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            result = _add(result, point)
        point = _add(point, point)
        s >>= 1
    return result


def _equal(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def _compress(point):
    zi = _inv(point[2])
    x, y = point[0] * zi % P, point[1] * zi % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decompress(data):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % P)


def _h(data):
    return int.from_bytes(hashlib.sha512(data).digest(), "little")


def _expand(secret):
    if len(secret) != 32:
        raise ValueError("the secret key must be 32 bytes")
    digest = hashlib.sha512(secret).digest()
    a = int.from_bytes(digest[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, digest[32:]


def public_key(secret):
    a, _ = _expand(secret)
    return _compress(_mul(a, G))


def sign(secret, message):
    a, prefix = _expand(secret)
    public = _compress(_mul(a, G))
    r = _h(prefix + message) % Q
    big_r = _compress(_mul(r, G))
    k = _h(big_r + public + message) % Q
    s = (r + k * a) % Q
    return big_r + s.to_bytes(32, "little")


def verify(public, message, signature):
    """True only for a valid signature of exactly this message by exactly this key."""
    if len(public) != 32 or len(signature) != 64:
        return False
    point_a = _decompress(public)
    point_r = _decompress(signature[:32])
    if point_a is None or point_r is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= Q:
        return False
    if _equal(_mul(8, point_a), (0, 1, 1, 0)):  # a key of tiny order would accept forged signatures
        return False
    k = _h(signature[:32] + public + message) % Q
    return _equal(_mul(s, G), _add(point_r, _mul(k, point_a)))
