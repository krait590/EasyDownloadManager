# Release and Update Signing

The updater trusts only Ed25519 signatures. The private key must stay in release CI or another offline secret store; never commit it, embed it in the installer, or pass it through browser/native-messaging APIs.

## Generate the project key once

Run this outside the repository and protect the output:

```powershell
python -c "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; from cryptography.hazmat.primitives import serialization as s; k=Ed25519PrivateKey.generate(); open('edm-update-private.pem','wb').write(k.private_bytes(s.Encoding.PEM,s.PrivateFormat.PKCS8,s.NoEncryption())); open('edm-update-public.b64','wb').write(__import__('base64').b64encode(k.public_key().public_bytes(s.Encoding.Raw,s.PublicFormat.Raw)))"
```

Store `edm-update-private.pem` as the CI secret `EDM_UPDATE_PRIVATE_KEY_PEM`. Store the contents of `edm-update-public.b64` as `EDM_UPDATE_PUBLIC_KEY`.

## Build a signed release

1. Build and size-gate the core installer:

```powershell
$env:EDM_UPDATE_PUBLIC_KEY = Get-Content edm-update-public.b64 -Raw
./build_release.ps1
```

The public key is packaged at `assets/update_public_key.txt` and is not a secret. Builds without it intentionally reject online updates.

2. Create `update-manifest.json` with this shape:

```json
{
  "version": "2.5.0",
  "channel": "stable",
  "platform": "windows-x64",
  "min_supported_version": "2.4.0",
  "published_at": "2026-10-26T00:00:00Z",
  "notes": "Release notes",
  "installer": {
    "url": "https://github.com/OWNER/REPO/releases/download/v2.5.0/EasyDownloadManager_Setup_2.5.0.exe",
    "filename": "EasyDownloadManager_Setup_2.5.0.exe",
    "size": 12345678,
    "sha256": "64 lowercase hex characters"
  }
}
```

3. Sign canonical JSON (UTF-8, sorted keys, compact separators, with `signature` excluded):

```powershell
python scripts/sign_update_manifest.py update-manifest.json --private-key $env:EDM_UPDATE_PRIVATE_KEY_PEM
```

4. Upload the signed manifest and installer to the GitHub Release. The client downloads only HTTPS GitHub hosts, verifies the signature before trusting version/hash metadata, rejects downgrades and minimum-version violations, and checks the installer's exact size and SHA256.

## Offline update package

Build a ZIP containing:

- `manifest.json` (the signed manifest)
- The installer named by `installer.filename`

The app recomputes the signature, size, SHA256 and archive path safety before allowing installation. No unsigned fallback is supported.
