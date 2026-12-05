"""Bootstrap for the cloud runner: decrypts the agent's code and files with the DESK_MASTER secret.
Holds no secret itself. Prints nothing (the workflow log is public)."""
import base64
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

HERE = Path(__file__).resolve().parent
APP = HERE / "app"


def key(label):
    m = os.environ["DESK_MASTER"].strip()
    m = base64.urlsafe_b64decode(m + "=" * (-len(m) % 4))
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"nse-desk", info=label.encode()).derive(m)


def unseal(blob, label):
    assert blob[:4] == b"NSD1"
    return AESGCM(key(label)).decrypt(blob[4:16], blob[16:], label.encode())


def untar(data, dest):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        t.extractall(dest, filter="data")


def branch_files(branch):
    """The files of one branch of this repository, or {} if it doesn't exist."""
    d = HERE / ("_" + branch)
    d.mkdir(exist_ok=True)
    url = f"https://x-access-token:{os.environ['GITHUB_TOKEN']}@github.com/{os.environ['GITHUB_REPOSITORY']}.git"
    r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", branch, url, str(d / "c")], capture_output=True)
    if r.returncode:
        return {}
    return {p.name: p for p in (d / "c").iterdir() if p.is_file()}


def restore():
    APP.mkdir(exist_ok=True)
    untar(unseal((HERE / "agent.bin").read_bytes(), "code"), APP)
    heavy = HERE / "_heavy" / "heavy.bin"
    if not heavy.exists():                       # no Actions cache yet: the weekly backup, else the PC's seed
        for branch in ("heavy-backup", "seed"):
            parts = branch_files(branch)
            names = sorted(n for n in parts if n.startswith("heavy."))
            if names:
                heavy.parent.mkdir(exist_ok=True)
                heavy.write_bytes(b"".join(parts[n].read_bytes() for n in names))
                with open(os.environ.get("GITHUB_ENV", os.devnull), "a") as f:
                    f.write("HEAVY_FROM_BACKUP=1\n")
                break
    if heavy.exists():
        untar(unseal(heavy.read_bytes(), "heavy"), APP)
        heavy.unlink()
    st = branch_files("state").get("state.bin")
    if st:
        untar(unseal(st.read_bytes(), "state"), APP)


if __name__ == "__main__":
    {"restore": restore}[sys.argv[1]]()
