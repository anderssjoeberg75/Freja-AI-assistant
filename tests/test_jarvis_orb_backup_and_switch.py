"""Tests verifying the previous Dust Orb is backed up and the new JARVIS holographic orb is active."""

from pathlib import Path
from backend.config import PROJECT_ROOT


CLIENT_DIR = Path(PROJECT_ROOT) / "client"


def test_previous_dust_orb_is_backed_up():
    backup_dir = CLIENT_DIR / "backups" / "dust-orb-no004"
    backed_up_orb = backup_dir / "dust-orb.js"
    backed_up_vis = backup_dir / "visualizer.js"
    readme = backup_dir / "README.md"

    assert backed_up_orb.is_file(), "Original dust-orb.js must be backed up"
    assert backed_up_vis.is_file(), "Original visualizer.js must be backed up"
    assert readme.is_file(), "Backup README with restore notes must exist"

    assert "class DustOrb" in backed_up_orb.read_text(encoding="utf-8") or "customElements.define('dust-orb'" in backed_up_orb.read_text(encoding="utf-8")
    assert "class DustOrbVisualizer" in backed_up_vis.read_text(encoding="utf-8")


def test_jarvis_orb_component_and_wiring():
    jarvis_orb_js = CLIENT_DIR / "js" / "jarvis-orb.js"
    assert jarvis_orb_js.is_file(), "client/js/jarvis-orb.js must exist"

    src = jarvis_orb_js.read_text(encoding="utf-8")
    assert "customElements.define('jarvis-orb'" in src or 'customElements.define("jarvis-orb"' in src
    for method in ("setState(", "setHue(", "setLight(", "setVoiceLevel(", "setSpectrum(", "pulse("):
        assert method in src, f"JarvisOrb is missing method {method}"

    index_html = (CLIENT_DIR / "index.html").read_text(encoding="utf-8")
    assert '<jarvis-orb id="freja-orb"' in index_html
    assert "js/jarvis-orb.js" in index_html

    vis_src = (CLIENT_DIR / "visualizer.js").read_text(encoding="utf-8")
    assert "class JarvisOrbVisualizer" in vis_src
    assert "window.DustOrbVisualizer =" in vis_src
    assert "window.ArcReactorVisualizer =" in vis_src
