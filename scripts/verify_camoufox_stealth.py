"""Verification script: launches a temporary Camoufox profile TWICE and verifies
that hardware/browser fingerprints remain 100% identical across sessions while
navigator.webdriver stays False.

Usage:
  .venv/bin/python scripts/verify_camoufox_stealth.py
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from threadstudio.services.camoufox_provider import CamoufoxProvider

_PROBE_JS = r"""() => {
    const canvas = document.createElement('canvas');
    canvas.width = 240;
    canvas.height = 60;
    const ctx = canvas.getContext('2d');
    ctx.textBaseline = 'top';
    ctx.font = '14px Arial';
    ctx.fillStyle = '#f60';
    ctx.fillRect(10, 10, 100, 30);
    ctx.fillStyle = '#069';
    ctx.fillText('Camoufox Persistence Check 2026', 2, 15);
    const canvasData = canvas.toDataURL();

    let webglVendor = null;
    let webglRenderer = null;
    try {
        const glCanvas = document.createElement('canvas');
        const gl = glCanvas.getContext('webgl') || glCanvas.getContext('experimental-webgl');
        if (gl) {
            const dbg = gl.getExtension('WEBGL_debug_renderer_info');
            if (dbg) {
                webglVendor = gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL);
                webglRenderer = gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL);
            }
        }
    } catch (e) {}

    return {
        webdriver: navigator.webdriver,
        userAgent: navigator.userAgent,
        platform: navigator.platform,
        hardwareConcurrency: navigator.hardwareConcurrency,
        screenWidth: screen.width,
        screenHeight: screen.height,
        devicePixelRatio: window.devicePixelRatio,
        timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        webglVendor,
        webglRenderer,
        canvasData,
    };
}"""


def _collect_snapshot(provider: CamoufoxProvider, profile_id: str) -> dict:
    def _task(context):
        page = context.pages[0] if context.pages else context.new_page()
        page.set_content("<html><body><h1>Probe</h1></body></html>")
        raw = page.evaluate(_PROBE_JS)
        raw["canvasHash"] = hashlib.sha256(str(raw.pop("canvasData", "")).encode("utf-8")).hexdigest()[:16]
        return raw

    try:
        return provider.run_in_session(profile_id, _task, auto_start=True, headless=True)
    finally:
        provider.kill_profile(profile_id)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="camoufox_verify_") as tmp:
        provider = CamoufoxProvider(profiles_root=Path(tmp))
        prof = provider.create_profile("verify-stealth", os_name="macos")

        print(f"[1/2] Launching Camoufox profile {prof.id[:8]} (Session 1)...")
        snap1 = _collect_snapshot(provider, prof.id)
        print("Session 1:", json.dumps(snap1, indent=2, ensure_ascii=False))

        print(f"[2/2] Relaunching same profile {prof.id[:8]} (Session 2)...")
        snap2 = _collect_snapshot(provider, prof.id)
        print("Session 2:", json.dumps(snap2, indent=2, ensure_ascii=False))

        mismatches = {
            k: (snap1.get(k), snap2.get(k))
            for k in snap1
            if snap1.get(k) != snap2.get(k)
        }
        if snap1.get("webdriver") is not False or snap2.get("webdriver") is not False:
            print("FAIL: navigator.webdriver is not False!")
            return 1
        if mismatches:
            print("FAIL: Fingerprint drifted across sessions:", json.dumps(mismatches, indent=2))
            return 1

        print("PASS: 100% fingerprint persistence verified across 2 independent Camoufox sessions!")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
