"""
Creates the key pair the Snowflake service user (GLOBAL_SALES_SVC) logs in with.

    pip install -r requirements.txt
    python scripts/generate_snowflake_keypair.py

Writes:
    keys/rsa_key.p8   PRIVATE key - stays on your machine, never commit it
    keys/rsa_key.pub  PUBLIC key  - goes into Snowflake

and prints the public key in the one-line form Snowflake's RSA_PUBLIC_KEY expects.
"""

from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEYS_DIR = Path(__file__).resolve().parent.parent / "keys"
PRIVATE = KEYS_DIR / "rsa_key.p8"
PUBLIC = KEYS_DIR / "rsa_key.pub"


def main():
    KEYS_DIR.mkdir(exist_ok=True)
    if PRIVATE.exists():
        raise SystemExit(f"{PRIVATE} already exists. Delete it first if you really want a new key.")

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    PRIVATE.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    PUBLIC.write_bytes(pub_pem)

    one_line = "".join(
        line for line in pub_pem.decode().splitlines() if "PUBLIC KEY" not in line
    )
    print(f"Private key written to {PRIVATE}")
    print(f"Public key written to  {PUBLIC}\n")
    print("Paste this into snowflake/01_setup_account.sql in place of <PUBLIC_KEY>:\n")
    print(one_line)


if __name__ == "__main__":
    main()
