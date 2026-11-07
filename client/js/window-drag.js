/**
 * Draggable HUD windows.
 *
 * Lets the user move the side panels (Neural Optics Scanner, Neural Chat Hub) and every
 * modal dialog by dragging its header. The offset is applied with the CSS `translate`
 * property rather than `transform`, so it never fights the modal `scaleUp` animation
 * (which animates `transform` with `forwards` fill) or the grid layout - the panel keeps
 * its grid slot and is only shifted visually.
 *
 * - Panel offsets persist in localStorage (`freja_window_pos_<id>`); modal offsets last
 *   until the page reloads.
 * - Double-clicking a header resets that window to its default position.
 * - A drag never triggers the header's click handler (e.g. the collapse toggle).
 * - Windows are clamped so their header always stays reachable on screen.
 * - When a moved panel is expanded (or the viewport shrinks), it is lifted just enough that
 *   its bottom edge stays on screen, so an expanded panel never hangs off the bottom.
 */
(function () {
    'use strict';

    const DRAG_THRESHOLD_PX = 5;
    const MIN_VISIBLE_PX = 60;
    const STORAGE_PREFIX = 'freja_window_pos_';
    const INTERACTIVE = 'button, input, select, textarea, a, label, [contenteditable="true"]';

    let topZ = 60;
    let suppressNextClick = false;

    const readStored = (id) => {
        try {
            const raw = localStorage.getItem(STORAGE_PREFIX + id);
            if (!raw) return null;
            const pos = JSON.parse(raw);
            return Number.isFinite(pos.x) && Number.isFinite(pos.y) ? pos : null;
        } catch (e) {
            return null;
        }
    };

    const writeStored = (id, pos) => {
        try {
            if (pos) localStorage.setItem(STORAGE_PREFIX + id, JSON.stringify(pos));
            else localStorage.removeItem(STORAGE_PREFIX + id);
        } catch (e) { /* storage unavailable - position just won't persist */ }
    };

    const applyOffset = (win, x, y) => {
        win.dataset.dragX = String(x);
        win.dataset.dragY = String(y);
        win.style.translate = (x || y) ? `${x}px ${y}px` : '';
    };

    const currentOffset = (win) => ({
        x: parseFloat(win.dataset.dragX) || 0,
        y: parseFloat(win.dataset.dragY) || 0,
    });

    /** Shrinks an offset so at least MIN_VISIBLE_PX of the header stays inside the viewport. */
    const clampOffset = (win, header, x, y) => {
        const off = currentOffset(win);
        const rect = header.getBoundingClientRect();
        // Untranslated header position.
        const baseLeft = rect.left - off.x;
        const baseTop = rect.top - off.y;
        const minX = MIN_VISIBLE_PX - (baseLeft + rect.width);
        const maxX = window.innerWidth - MIN_VISIBLE_PX - baseLeft;
        const minY = -baseTop;
        const maxY = window.innerHeight - MIN_VISIBLE_PX - baseTop;
        return {
            x: Math.round(Math.min(maxX, Math.max(minX, x))),
            y: Math.round(Math.min(maxY, Math.max(minY, y))),
        };
    };

    // Matches the `.hud-panel` max-height transition (0.35s) plus a small margin.
    const EXPAND_SETTLE_MS = 450;
    const BOTTOM_MARGIN_PX = 8;

    /**
     * Lifts a moved, expanded window so its bottom edge stays inside the viewport. Only the
     * vertical offset is reduced, and never past the point where the header would leave the top.
     */
    const fitBottom = (win, header, storageId) => {
        if (!win || !header || win.offsetParent === null || win.classList.contains('is-collapsed')) return;
        const off = currentOffset(win);
        if (!off.y) return;
        const overflow = win.getBoundingClientRect().bottom - (window.innerHeight - BOTTOM_MARGIN_PX);
        if (overflow <= 0) return;
        const pos = clampOffset(win, header, off.x, off.y - overflow);
        if (pos.y === off.y) return;
        applyOffset(win, pos.x, pos.y);
        if (storageId) writeStored(storageId, pos);
        console.info(`[WINDOW-DRAG] #${win.id || 'window'} lifted ${off.y - pos.y}px to keep its bottom edge on screen`);
    };

    const makeDraggable = (win, header, storageId) => {
        if (!win || !header || header.dataset.dragReady) return;
        header.dataset.dragReady = 'true';
        header.classList.add('drag-handle');
        header.title = header.title || 'Drag to move · double-click to reset';

        if (storageId) {
            const stored = readStored(storageId);
            if (stored) {
                applyOffset(win, stored.x, stored.y);
                // A position saved on a taller screen may leave the panel hanging off the bottom.
                setTimeout(() => fitBottom(win, header, storageId), EXPAND_SETTLE_MS);
            }
        }

        header.addEventListener('pointerdown', (e) => {
            if (e.button !== 0 || e.target.closest(INTERACTIVE)) return;

            const start = { px: e.clientX, py: e.clientY, ...currentOffset(win) };
            let dragging = false;

            const onMove = (ev) => {
                const dx = ev.clientX - start.px;
                const dy = ev.clientY - start.py;
                if (!dragging) {
                    if (Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) return;
                    dragging = true;
                    win.classList.add('is-dragging');
                    if (storageId) win.style.zIndex = String(++topZ);
                }
                const pos = clampOffset(win, header, start.x + dx, start.y + dy);
                applyOffset(win, pos.x, pos.y);
                ev.preventDefault();
            };

            const onUp = () => {
                window.removeEventListener('pointermove', onMove);
                window.removeEventListener('pointerup', onUp);
                window.removeEventListener('pointercancel', onUp);
                if (!dragging) return;
                win.classList.remove('is-dragging');
                suppressNextClick = true;
                setTimeout(() => { suppressNextClick = false; }, 0);
                if (storageId) writeStored(storageId, currentOffset(win));
            };

            // Listen on window, not the header: a fast pointer leaves the header before the
            // drag threshold is crossed, and those moves would otherwise be lost.
            window.addEventListener('pointermove', onMove);
            window.addEventListener('pointerup', onUp);
            window.addEventListener('pointercancel', onUp);
        });

        // Expanding a collapsed panel grows it downwards; refit once the animation settles.
        if (storageId && 'MutationObserver' in window) {
            let wasCollapsed = win.classList.contains('is-collapsed');
            let settleTimer = null;
            new MutationObserver(() => {
                const collapsed = win.classList.contains('is-collapsed');
                if (wasCollapsed && !collapsed) {
                    clearTimeout(settleTimer);
                    settleTimer = setTimeout(() => fitBottom(win, header, storageId), EXPAND_SETTLE_MS);
                }
                wasCollapsed = collapsed;
            }).observe(win, { attributes: true, attributeFilter: ['class'] });
        }

        header.addEventListener('dblclick', (e) => {
            if (e.target.closest(INTERACTIVE)) return;
            applyOffset(win, 0, 0);
            if (storageId) {
                writeStored(storageId, null);
                win.style.zIndex = '';
            }
        });
    };

    // A drag ends with a click on the header; swallow it so it doesn't toggle collapse.
    document.addEventListener('click', (e) => {
        if (suppressNextClick) {
            suppressNextClick = false;
            e.stopPropagation();
            e.preventDefault();
        }
    }, true);

    // Keep floating windows reachable after the viewport shrinks.
    window.addEventListener('resize', () => {
        document.querySelectorAll('.drag-handle').forEach((header) => {
            const win = header.closest('.hud-panel, .modal-content');
            if (!win || win.offsetParent === null) return;
            const off = currentOffset(win);
            if (!off.x && !off.y) return;
            const pos = clampOffset(win, header, off.x, off.y);
            applyOffset(win, pos.x, pos.y);
            if (win.classList.contains('hud-panel')) fitBottom(win, header, win.id || null);
        });
    });

    const init = () => {
        document.querySelectorAll('.hud-panel[id]').forEach((panel) => {
            makeDraggable(panel, panel.querySelector(':scope > .panel-header'), panel.id);
        });
        document.querySelectorAll('.hud-modal .modal-content').forEach((content) => {
            makeDraggable(content, content.querySelector(':scope > .modal-header'), null);
        });
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    window.FrejaWindowDrag = { makeDraggable };
})();
