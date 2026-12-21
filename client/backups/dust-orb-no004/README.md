# Dust ORB No.004 Backup

Preserved backup of Freja's previous **Dust ORB No.004** particle core visualizer before switching to the holographic JARVIS core & technical reticle orb.

## Files
- `dust-orb.js` — Copy of `client/vendor/dust-orb.js` (`<dust-orb>` custom element).
- `visualizer.js` — Copy of the original `client/visualizer.js` (`DustOrbVisualizer`).

## How to restore
1. Copy `backups/dust-orb-no004/visualizer.js` back over `client/visualizer.js` (note: `client/vendor/dust-orb.js` is also kept in `client/vendor/`).
2. In `client/index.html`, change `<jarvis-orb id="freja-orb"></jarvis-orb>` back to `<dust-orb id="freja-orb"></dust-orb>` and restore the `.orb-ambient-glow` gradient in `client/style.css` if desired.
