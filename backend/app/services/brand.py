"""Logo and heartbeat animations embedded in the emails (as inline images, cid:...).

Looked up in ASSETS_DIR (default /opt/modern-algos-heartbeat-platform/assets, filled by the upgrade from
/opt/modern-algos-assets or from the existing heartbeat notifier), then /opt/modern-algos-assets.
The other animations (alerts, back to normal, server down, report) are built into the platform
(app/assets/email, made by deploy/tools/make_email_animations.py in the same style); a file with the same
name in ASSETS_DIR replaces the built-in one.
Missing files are simply left out: the email then shows the text logo and no animation.
"""
from __future__ import annotations

import base64
import os

from app.core.config import get_settings

FILES = {"ma-logo": ("modern-algos-logo.png", "png"),
         "ma-hb-ok": ("heartbeat-ok.gif", "gif"),
         "ma-hb-missing": ("heartbeat-missing.gif", "gif"),
         "ma-alert-warning": ("alert-warning.gif", "gif"),
         "ma-alert-critical": ("alert-critical.gif", "gif"),
         "ma-alert-resolved": ("alert-resolved.gif", "gif"),
         "ma-server-down": ("server-down.gif", "gif"),
         "ma-report": ("report.gif", "gif")}
BUILT_IN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "email")
_cache: dict[str, tuple[float, bytes]] = {}


def _dirs() -> list[str]:
    return [get_settings().assets_dir, "/opt/modern-algos-assets", BUILT_IN]


def image(cid: str) -> tuple[bytes, str] | None:
    name, subtype = FILES[cid]
    for d in _dirs():
        path = os.path.join(d, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        hit = _cache.get(path)
        if hit is None or hit[0] != mtime:
            try:
                with open(path, "rb") as fh:
                    hit = (mtime, fh.read())
            except OSError:
                continue
            _cache[path] = hit
        return hit[1], subtype
    return None


def has(cid: str) -> bool:
    return image(cid) is not None


def used_in(html: str) -> list[tuple[str, bytes, str]]:
    """(cid, bytes, subtype) of every brand image the HTML refers to and that exists."""
    out = []
    for cid in FILES:
        if f"cid:{cid}" in html:
            img = image(cid)
            if img:
                out.append((cid, img[0], img[1]))
    return out


def inline_for_preview(html: str) -> str:
    """For the in-platform preview: cid: references become data: URLs (the email itself uses cid)."""
    for cid, data, subtype in used_in(html):
        html = html.replace(f"cid:{cid}", f"data:image/{subtype};base64,{base64.b64encode(data).decode()}")
    return html
