#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ed25519: the test vectors of RFC 8032 section 7.1, and the ways a signature must fail.
Run:  python tests/test_ed25519.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import ed25519  # noqa: E402

# (secret, public, message, signature) from RFC 8032, 7.1
VECTORS = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
     "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
     "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     None,  # the public key of vector 3 is derived below and must give the signature of the RFC
     "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]


class Rfc8032(unittest.TestCase):
    def test_vector_1_and_2(self):
        for secret, public, message, signature in VECTORS[:2]:
            secret, public = bytes.fromhex(secret), bytes.fromhex(public)
            message, signature = bytes.fromhex(message), bytes.fromhex(signature)
            self.assertEqual(ed25519.public_key(secret), public)
            self.assertEqual(ed25519.sign(secret, message), signature)
            self.assertTrue(ed25519.verify(public, message, signature))

    def test_vector_3_signature_is_checked_against_its_own_derived_key(self):
        secret, _, message, signature = VECTORS[2]
        secret, message, signature = bytes.fromhex(secret), bytes.fromhex(message), bytes.fromhex(signature)
        public = ed25519.public_key(secret)
        self.assertEqual(ed25519.sign(secret, message), signature)
        self.assertTrue(ed25519.verify(public, message, signature))


class Failures(unittest.TestCase):
    def setUp(self):
        self.secret = bytes(range(32))
        self.public = ed25519.public_key(self.secret)
        self.message = b'{"version": "1.0.1"}'
        self.signature = ed25519.sign(self.secret, self.message)

    def test_good(self):
        self.assertTrue(ed25519.verify(self.public, self.message, self.signature))

    def test_changed_message(self):
        self.assertFalse(ed25519.verify(self.public, self.message + b" ", self.signature))

    def test_every_bit_of_the_signature_matters(self):
        for i in (0, 31, 32, 63):
            bad = bytearray(self.signature)
            bad[i] ^= 1
            self.assertFalse(ed25519.verify(self.public, self.message, bytes(bad)), i)

    def test_other_key(self):
        other = ed25519.public_key(bytes(32))
        self.assertFalse(ed25519.verify(other, self.message, self.signature))

    def test_rubbish_input_is_false_not_an_exception(self):
        for pub, sig in ((b"", self.signature), (self.public, b""), (self.public, bytes(64)),
                         (b"\xff" * 32, self.signature), (self.public, b"\xff" * 64)):
            self.assertFalse(ed25519.verify(pub, self.message, sig))

    def test_keys_of_tiny_order_are_refused(self):
        zero_y = bytes(32)  # y = 0: a point of order 4
        identity = (1).to_bytes(32, "little")  # y = 1: the identity itself
        for key in (zero_y, identity):
            for s in (0, 1):
                sig = identity + s.to_bytes(32, "little")
                self.assertFalse(ed25519.verify(key, self.message, sig))

    def test_s_not_reduced_is_refused(self):
        s = int.from_bytes(self.signature[32:], "little") + ed25519.Q
        forged = self.signature[:32] + s.to_bytes(32, "little")
        self.assertFalse(ed25519.verify(self.public, self.message, forged))

    def test_fast_enough_for_a_printer(self):
        import time
        t = time.perf_counter()
        ed25519.verify(self.public, self.message, self.signature)
        self.assertLess(time.perf_counter() - t, 1.0)


if __name__ == "__main__":
    unittest.main()
