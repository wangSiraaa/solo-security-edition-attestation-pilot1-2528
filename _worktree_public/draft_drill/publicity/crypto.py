"""真实非对称签名适配层（Ed25519，经本机 OpenSSL CLI）。

与上层借稿演练里的虚构 HMAC 不同，这里使用真实的 Ed25519 公私钥对：

- 馆内签发端（固定馆端/公示办公室）持有 **私钥**，只有它能签名；
- 门厅核验窗和节目册只持有 **公钥**，任何持有公钥的人都能独立验签，
  不需要接触私钥，也不需要信任核验窗本身。

本模块只做密钥生成、签名和验签三件事；密钥仍是**本地演练密钥**，
不代表任何真实机构的生产根证书。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

from ..security import canonical_bytes


class OpenSSLUnavailable(RuntimeError):
    """本机没有可用的 OpenSSL 3.x（需要 Ed25519 支持）。"""


def _openssl_bin() -> str:
    openssl = shutil.which("openssl")
    if openssl is None:
        raise OpenSSLUnavailable("未找到 openssl 可执行文件，无法做真实 Ed25519 签名")
    return openssl


def _run(args: list[str], *, input_bytes: bytes | None = None) -> bytes:
    proc = subprocess.run(
        [_openssl_bin(), *args],
        input=input_bytes,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"openssl 调用失败：{' '.join(args)}：{detail}")
    return proc.stdout


@dataclass(frozen=True)
class Ed25519KeyPair:
    """馆内签发端持有的密钥对；私钥绝不离开签发端。"""

    key_id: str
    private_pem: str
    public_pem: str

    @classmethod
    def generate(cls, key_id: str) -> "Ed25519KeyPair":
        with tempfile.TemporaryDirectory() as tmp:
            priv_path = os.path.join(tmp, "priv.pem")
            pub_path = os.path.join(tmp, "pub.pem")
            _run(["genpkey", "-algorithm", "ED25519", "-out", priv_path])
            _run(["pkey", "-in", priv_path, "-pubout", "-out", pub_path])
            with open(priv_path, "r", encoding="utf-8") as fh:
                private_pem = fh.read()
            with open(pub_path, "r", encoding="utf-8") as fh:
                public_pem = fh.read()
        return cls(key_id=key_id, private_pem=private_pem, public_pem=public_pem)


@dataclass(frozen=True)
class PublicKey:
    """分发给节目册和门厅核验窗的公钥；可公开复制。"""

    key_id: str
    public_pem: str

    @classmethod
    def from_keypair(cls, pair: Ed25519KeyPair) -> "PublicKey":
        return cls(key_id=pair.key_id, public_pem=pair.public_pem)


def _write_tmp(directory: str, name: str, content: bytes | str) -> str:
    path = os.path.join(directory, name)
    mode = "wb" if isinstance(content, bytes) else "w"
    with open(path, mode) as fh:  # type: ignore[call-overload]
        fh.write(content)  # type: ignore[arg-type]
    return path


class Signer:
    """私钥签名器；只在馆内签发端实例化。"""

    def __init__(self, pair: Ed25519KeyPair) -> None:
        self.key_id = pair.key_id
        self._private_pem = pair.private_pem

    def sign(self, payload: dict) -> bytes:
        message = canonical_bytes(payload)
        with tempfile.TemporaryDirectory() as tmp:
            key_path = _write_tmp(tmp, "priv.pem", self._private_pem)
            msg_path = _write_tmp(tmp, "msg.bin", message)
            sig_path = os.path.join(tmp, "sig.bin")
            _run(
                [
                    "pkeyutl",
                    "-sign",
                    "-inkey",
                    key_path,
                    "-rawin",
                    "-in",
                    msg_path,
                    "-out",
                    sig_path,
                ]
            )
            with open(sig_path, "rb") as fh:
                return fh.read()


class Verifier:
    """纯公钥验证器；门厅核验窗和任何外部访客都可持有。"""

    def __init__(self, key: PublicKey) -> None:
        self.key_id = key.key_id
        self._public_pem = key.public_pem

    def verify(self, payload: dict, signature: bytes) -> bool:
        message = canonical_bytes(payload)
        with tempfile.TemporaryDirectory() as tmp:
            key_path = _write_tmp(tmp, "pub.pem", self._public_pem)
            msg_path = _write_tmp(tmp, "msg.bin", message)
            sig_path = _write_tmp(tmp, "sig.bin", signature)
            proc = subprocess.run(
                [
                    _openssl_bin(),
                    "pkeyutl",
                    "-verify",
                    "-pubin",
                    "-inkey",
                    key_path,
                    "-rawin",
                    "-in",
                    msg_path,
                    "-sigfile",
                    sig_path,
                ],
                capture_output=True,
                check=False,
            )
            return proc.returncode == 0
