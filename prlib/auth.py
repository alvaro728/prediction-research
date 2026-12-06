"""Kalshi API key request signing (Ed25519 or RSA-PSS).

Pre-sign text is: timestamp_ms + METHOD + path (path without query string).
See https://docs.kalshi.com/getting_started/api_keys

Keys are read from the environment only, never from the repo:
  KALSHI_KEY_ID             the key ID shown when the key was created
  KALSHI_PRIVATE_KEY_PATH   path to the PEM file, kept outside the repo
"""
from __future__ import annotations

import base64
import os
import time


class Signer:
    def __init__(self, key_id: str, private_key) -> None:
        self.key_id = key_id
        self.key = private_key

    @classmethod
    def from_env(cls, key_var="KALSHI_KEY_ID", path_var="KALSHI_PRIVATE_KEY_PATH") -> "Signer | None":
        key_id = os.environ.get(key_var)
        path = os.environ.get(path_var)
        if not key_id or not path:
            return None
        from cryptography.hazmat.primitives import serialization

        with open(os.path.expanduser(path), "rb") as fh:
            key = serialization.load_pem_private_key(fh.read(), password=None)
        return cls(key_id, key)

    def sign(self, text: str) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

        msg = text.encode()
        if isinstance(self.key, ed25519.Ed25519PrivateKey):
            sig = self.key.sign(msg)
        elif isinstance(self.key, rsa.RSAPrivateKey):
            sig = self.key.sign(
                msg,
                padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
                hashes.SHA256(),
            )
        else:
            raise TypeError("Unsupported key type; use Ed25519 or RSA")
        return base64.b64encode(sig).decode()

    def headers(self, method: str, path: str) -> dict:
        ts = str(int(time.time() * 1000))
        return {
            "KALSHI-ACCESS-KEY": self.key_id,
            "KALSHI-ACCESS-TIMESTAMP": ts,
            "KALSHI-ACCESS-SIGNATURE": self.sign(ts + method.upper() + path.split("?")[0]),
        }
