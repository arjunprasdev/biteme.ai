"""Generate VAPID keys for Web Push. Paste the output into backend/.env.
The frontend needs no key: it fetches the public key from GET /api/push/public-key.

  python -m scripts.gen_vapid
"""
import base64

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid01


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def main() -> None:
    v = Vapid01()
    v.generate_keys()
    pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    priv = v.private_key.private_numbers().private_value.to_bytes(32, "big")
    print(f"VAPID_PUBLIC_KEY={b64u(pub)}\nVAPID_PRIVATE_KEY={b64u(priv)}")


if __name__ == "__main__":
    main()
