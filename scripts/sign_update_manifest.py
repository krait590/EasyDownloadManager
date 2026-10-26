"""Sign an update manifest with an Ed25519 private key supplied outside the repo."""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from edm.updater import canonical_manifest  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--private-key", default="", help="PEM text; prefer EDM_UPDATE_PRIVATE_KEY_PEM")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    pem = args.private_key or os.environ.get("EDM_UPDATE_PRIVATE_KEY_PEM", "")
    if not pem:
        raise SystemExit("EDM_UPDATE_PRIVATE_KEY_PEM is required")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    key = load_pem_private_key(pem.encode("ascii"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit("The signing key must be Ed25519")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    signature = key.sign(canonical_manifest(manifest))
    manifest["signature"] = base64.b64encode(signature).decode("ascii")
    output = args.output or args.manifest
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Signed {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
