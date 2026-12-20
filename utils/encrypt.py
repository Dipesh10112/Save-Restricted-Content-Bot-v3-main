# crypto_ops.py
from functools import lru_cache
from cryptography.hazmat.primitives import hashes as hsh
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC as PBK
from cryptography.hazmat.primitives.ciphers import Cipher as Cp, algorithms as alg, modes as md
import base64 as b64
import os as osy
from config import MASTER_KEY as M1, IV_KEY as I1


@lru_cache(maxsize=4)
def _derive_key(pwd: str, slt: str, length: int = 16) -> bytes:
    kdf = PBK(
        algorithm=hsh.SHA256(),
        length=length,
        salt=slt.encode(),
        iterations=100000,
    )
    return kdf.derive(pwd.encode())


def dyk(pwd=None, slt=None, l=16):
    pwd = M1 if pwd is None else pwd
    slt = I1 if slt is None else slt
    if not pwd or not slt:
        raise ValueError("MASTER_KEY and IV_KEY must be set in environment variables.")
    return _derive_key(pwd, slt, l)


def ecs(s: str) -> str:
    k = dyk()
    n = osy.urandom(12)
    cp = Cp(alg.AES(k), md.GCM(n))
    enc = cp.encryptor()
    ct = enc.update(s.encode()) + enc.finalize()
    tg = enc.tag
    return b64.b64encode(n + tg + ct).decode()


def dcs(ed: str) -> str:
    k = dyk()
    try:
        dat = b64.b64decode(ed.encode(), validate=True)
        if len(dat) < 28:
            raise ValueError("Encrypted payload is too short.")
        n = dat[:12]
        tg = dat[12:28]
        ct = dat[28:]
        cp = Cp(alg.AES(k), md.GCM(n, tg))
        dec = cp.decryptor()
        res = dec.update(ct) + dec.finalize()
        return res.decode()
    except Exception as e:
        raise ValueError(f"Failed to decrypt session data: {e}") from e
