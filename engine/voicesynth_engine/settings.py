"""Machine-local settings shared by the app, the server and the CLI.

Tool paths name programs that get run, so only someone at this computer may change them;
the REST API never writes them.
"""

import json
import os

from . import paths

DEFAULTS = {"libraries": [], "facefx": "", "fonix": "", "xwmaencode": "", "game": "",
            "lip_server": "", "lip_token": "", "server_token": "",
            "remote_url": "", "remote_token": "",
            "output_dir": "", "share_on_start": False, "share_network": False}


def load() -> dict:
    try:
        saved = json.loads((paths.DATA_DIR / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save(**changes) -> dict:
    unknown = set(changes) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown setting: {', '.join(sorted(unknown))}")
    data = {**load(), **changes}
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    file = paths.DATA_DIR / "settings.json"
    file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(file, 0o600)  # it holds access tokens
    return data
