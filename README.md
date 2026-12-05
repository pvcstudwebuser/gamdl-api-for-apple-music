# ArchiveTune GAMDL Bridge

This companion service connects the ArchiveTune `.arch` module to an existing local GAMDL installation.
It does not include GAMDL, Apple account credentials, cookies, or any media. Configure GAMDL separately under the same operating-system user that runs this bridge.

## Requirements

- Python 3.10+
- GAMDL installed and already configured for your own account/session
- A machine reachable from the Android device running ArchiveTune

GAMDL project: https://github.com/glomatico/gamdl

## Install

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
pip install gamdl
```

Set a long random API key and the work/output paths. Example Linux/macOS:

```bash
export GAMDL_API_KEY='replace-with-a-long-random-secret'
export GAMDL_BIN='gamdl'
export GAMDL_WORKDIR="$HOME"
export GAMDL_OUTPUT_ROOT="$HOME/.cache/gamdl-archivetune"
export GAMDL_TIMEOUT_SECONDS='1200'
uvicorn app:app --host 0.0.0.0 --port 8787
```

On Windows PowerShell, set the same environment variables with `$env:NAME='value'`, then run `uvicorn app:app --host 0.0.0.0 --port 8787`.

The bridge intentionally relies on GAMDL's own configuration file/cookies/wrapper settings. Run it as the same OS user and set `GAMDL_WORKDIR` to the directory in which your GAMDL configuration and any relative cookie path are valid. Verify GAMDL works from that account before connecting ArchiveTune.

## Configure ArchiveTune

Import `apple-music-gamdl-archivetune-1.1.0.arch`, then open its settings:

- GAMDL bridge URL: `http://LAN-IP-OF-SERVER:8787` (use HTTPS when accessed outside a trusted LAN)
- GAMDL bridge API key: exactly the value of `GAMDL_API_KEY`
- Storefront: e.g. `us` or `ph`
- Audio quality: ALAC, AAC 256, AAC Web 256, AAC-HE 64, or AAC-HE Web 64

Test the bridge from the machine running ArchiveTune (replace the key):

```bash
curl -H 'X-API-Key: replace-with-a-long-random-secret' http://LAN-IP-OF-SERVER:8787/health
```

Expected response when GAMDL is on PATH: `{"ok":true,"gamdl":"gamdl"}`.

## Notes

- Search uses Apple's public iTunes Search API. Stream resolution asks the bridge to run GAMDL for the selected Apple track ID and quality.
- The bridge caches completed audio by track ID and codec. Clear `GAMDL_OUTPUT_ROOT` to remove the cache.
- The module labels are requests to GAMDL, not guarantees of availability. ALAC may fail for a track or account/configuration; the bridge returns an error rather than silently pretending a different codec was selected.
- The module declares a generic `audio/mp4` container and does not claim an actual codec/bit depth from a filename. Actual codec availability depends on GAMDL's result and the device decoder.
- The service is protected by an API key but has no user-management system. Do not expose it directly to the public internet. Use a firewall and, for remote access, HTTPS plus a trusted VPN/reverse proxy.
- GAMDL's current README documents `alac`, `aac`, `aac-web`, `aac-he`, and `aac-he-web` codec names. ALAC requires a compatible authenticated setup; consult GAMDL's own documentation for account requirements and limitations.
