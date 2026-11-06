/**
 * F.R.E.J.A. Panel Layout - free placement of HUD side panels.
 *
 * Lets the operator drag the Neural Optics Scanner and Neural Chat Hub panels by
 * their header to any position on screen, both when collapsed and when expanded.
 * A dragged panel becomes "floating" (position: fixed) and leaves the main grid,
 * so the orb gets the freed space. Floating panels can also be resized from the
 * bottom-right corner while expanded. Position and size persist in localStorage;
 * the dock button in the header returns a panel to its original grid slot.
 */
(function () {
    'use strict';

    const STORAGE_PREFIX = 'freja_panel_layout_';
    const DRAG_THRESHOLD_PX = 5;
    const MIN_VISIBLE_PX = 60;   // how much of a panel must stay on screen
    const MIN_WIDTH_PX = 220;
    const MIN_HEIGHT_PX = 160;
    const BASE_Z_INDEX = 60;

    let zCounter = BASE_Z_INDEX;
    let onLayoutChange = () => {};

    function storageKey(panel) {
        return STORAGE_PREFIX + panel.id;
    }

    function loadLayout(panel) {
        try {
            const raw = localStorage.getItem(storageKey(panel));
            if (!raw) return null;
            const data = JSON.parse(raw);
            if (typeof data?.x !== 'number' || typeof data?.y !== 'number') return null;
            return data;
        } catch (err) {
            console.warn(`[PANEL-LAYOUT] Could not read saved layout for #${panel.id}:`, err);
            return null;
        }
    }

    function saveLayout(panel) {
        if (!panel.classList.contains('is-floating')) return;
        const data = {
            x: parseFloat(panel.style.left) || 0,
            y: parseFloat(panel.style.top) || 0,
            w: parseFloat(panel.style.width) || null,
            h: panel.dataset.floatHeight ? parseFloat(panel.dataset.floatHeight) : null,
        };
        try {
            localStorage.setItem(storageKey(panel), JSON.stringify(data));
        } catch (err) {
            console.warn(`[PANEL-LAYOUT] Could not save layout for #${panel.id}:`, err);
        }
    }

    function clearLayout(panel) {
        try {
            localStorage.removeItem(storageKey(panel));
        } catch (err) { /* storage unavailable: nothing to clear */ }
    }

    /** Keep at least MIN_VISIBLE_PX of the panel (and its whole header row) on screen. */
    function clampPosition(panel, x, y) {
        const width = panel.offsetWidth || MIN_WIDTH_PX;
        const maxX = window.innerWidth - MIN_VISIBLE_PX;
        const minX = MIN_VISIBLE_PX - width;
        const maxY = window.innerHeight - 50;
        return {
            x: Math.round(Math.min(Math.max(x, minX), maxX)),
            y: Math.round(Math.min(Math.max(y, 0), Math.max(0, maxY))),
        };
    }

    function applyHeight(panel) {
        const h = panel.dataset.floatHeight;
        if (h && !panel.classList.contains('is-collapsed')) {
            const maxH = Math.max(MIN_HEIGHT_PX, window.innerHeight - (parseFloat(panel.style.top) || 0) - 8);
            panel.style.height = Math.min(parseFloat(h), maxH) + 'px';
        } else {
            panel.style.removeProperty('height');
        }
    }

    function bringToFront(panel) {
        zCounter += 1;
        panel.style.zIndex = String(zCounter);
    }

    function setFloating(panel, x, y, w, h) {
        panel.classList.add('is-floating');
        if (w) panel.style.width = Math.max(MIN_WIDTH_PX, w) + 'px';
        if (h) panel.dataset.floatHeight = String(Math.max(MIN_HEIGHT_PX, h));
        const pos = clampPosition(panel, x, y);
        panel.style.left = pos.x + 'px';
        panel.style.top = pos.y + 'px';
        applyHeight(panel);
        bringToFront(panel);
    }

    function dock(panel) {
        panel.classList.remove('is-floating');
        ['left', 'top', 'width', 'height', 'z-index'].forEach(p => panel.style.removeProperty(p));
        delete panel.dataset.floatHeight;
        clearLayout(panel);
        console.info(`[PANEL-LAYOUT] #${panel.id} docked back into the grid`);
        onLayoutChange(panel, 'docked');
    }

    function makeDraggable(panel) {
        const header = panel.querySelector('.panel-header');
        if (!header) return;

        let drag = null;
        let suppressNextClick = false;

        header.addEventListener('pointerdown', (e) => {
            if (e.button !== 0) return;
            if (e.target.closest('button, input, select, a')) return;
            const rect = panel.getBoundingClientRect();
            drag = {
                pointerId: e.pointerId,
                startX: e.clientX,
                startY: e.clientY,
                offsetX: e.clientX - rect.left,
                offsetY: e.clientY - rect.top,
                rect,
                active: false,
            };
            // Track on window: the pointer quickly leaves the 50px header while dragging.
            window.addEventListener('pointermove', onMove);
            window.addEventListener('pointerup', endDrag);
            window.addEventListener('pointercancel', endDrag);
        });

        const onMove = (e) => {
            if (!drag || e.pointerId !== drag.pointerId) return;
            if (!drag.active) {
                const dist = Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY);
                if (dist < DRAG_THRESHOLD_PX) return;
                drag.active = true;
                panel.classList.add('is-dragging');
                if (!panel.classList.contains('is-floating')) {
                    // Lift the panel out of the grid at its current on-screen geometry.
                    const collapsed = panel.classList.contains('is-collapsed');
                    setFloating(panel, drag.rect.left, drag.rect.top, drag.rect.width,
                        collapsed ? null : drag.rect.height);
                    onLayoutChange(panel, 'floating');
                } else {
                    bringToFront(panel);
                }
            }
            e.preventDefault();
            const pos = clampPosition(panel, e.clientX - drag.offsetX, e.clientY - drag.offsetY);
            panel.style.left = pos.x + 'px';
            panel.style.top = pos.y + 'px';
        };

        const endDrag = (e) => {
            if (!drag || (e && e.pointerId !== drag.pointerId)) return;
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', endDrag);
            window.removeEventListener('pointercancel', endDrag);
            if (drag.active) {
                suppressNextClick = true;
                // Only a click that follows right after the drag is swallowed.
                setTimeout(() => { suppressNextClick = false; }, 0);
                panel.classList.remove('is-dragging');
                applyHeight(panel);
                saveLayout(panel);
                console.info(`[PANEL-LAYOUT] #${panel.id} moved to (${panel.style.left}, ${panel.style.top})`);
            }
            drag = null;
        };

        // A drag must not also count as a click (which would collapse/expand the panel).
        panel.addEventListener('click', (e) => {
            if (suppressNextClick) {
                suppressNextClick = false;
                e.stopPropagation();
                e.preventDefault();
            }
        }, true);

        // Clicking anywhere on a floating panel raises it above the other one.
        panel.addEventListener('pointerdown', () => {
            if (panel.classList.contains('is-floating')) bringToFront(panel);
        });

        // Dock button (only visible while floating).
        const actions = header.querySelector('.panel-header-actions');
        if (actions && !actions.querySelector('.btn-panel-dock')) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'panel-header-btn btn-panel-dock';
            btn.title = 'Docka tillbaka panelen';
            btn.setAttribute('aria-label', 'Docka tillbaka panelen');
            btn.innerHTML = '<i class="fa-solid fa-thumbtack"></i>';
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                dock(panel);
            });
            actions.insertBefore(btn, actions.firstChild);
        }

        // Persist manual resizes (CSS `resize: both`) while floating and expanded.
        if ('ResizeObserver' in window) {
            let resizeTimer = null;
            new ResizeObserver(() => {
                if (!panel.classList.contains('is-floating') || panel.classList.contains('is-collapsed')
                    || panel.classList.contains('is-dragging')) return;
                clearTimeout(resizeTimer);
                resizeTimer = setTimeout(() => {
                    const rect = panel.getBoundingClientRect();
                    if (rect.height < MIN_HEIGHT_PX) return;
                    panel.dataset.floatHeight = String(Math.round(rect.height));
                    panel.style.width = Math.round(rect.width) + 'px';
                    saveLayout(panel);
                }, 200);
            }).observe(panel);
        }

        // Restore saved placement.
        const saved = loadLayout(panel);
        if (saved) {
            setFloating(panel, saved.x, saved.y, saved.w, saved.h);
            fitInViewport(panel);
            console.info(`[PANEL-LAYOUT] #${panel.id} restored at (${saved.x}, ${saved.y})`);
        }
    }

    /** After expanding or a window resize, lift the panel so its bottom edge stays on screen. */
    function fitInViewport(panel) {
        if (!panel.classList.contains('is-collapsed')) {
            // Use the target height, not the live rect: the expand animation is still running.
            const targetH = parseFloat(panel.dataset.floatHeight) || Math.min(640, window.innerHeight - 140);
            const top = parseFloat(panel.style.top) || 0;
            const overflow = top + targetH - (window.innerHeight - 8);
            if (overflow > 0) panel.style.top = Math.max(0, Math.round(top - overflow)) + 'px';
        }
        applyHeight(panel);
        const pos = clampPosition(panel, parseFloat(panel.style.left) || 0, parseFloat(panel.style.top) || 0);
        panel.style.left = pos.x + 'px';
        panel.style.top = pos.y + 'px';
    }

    function refresh(panel) {
        if (panel && panel.classList.contains('is-floating')) {
            fitInViewport(panel);
            saveLayout(panel);
        }
    }

    window.addEventListener('resize', () => {
        document.querySelectorAll('.hud-panel.is-floating').forEach(fitInViewport);
    });

    window.FrejaPanelLayout = {
        /**
         * @param {string[]} panelIds  panels to make freely placeable
         * @param {(panel: HTMLElement, state: string) => void} onChange  called on float/dock
         */
        init(panelIds, onChange) {
            if (typeof onChange === 'function') onLayoutChange = onChange;
            panelIds.forEach(id => {
                const panel = document.getElementById(id);
                if (panel) makeDraggable(panel);
            });
        },
        refresh,
        dock,
        isFloating: (panel) => !!panel && panel.classList.contains('is-floating'),
    };
})();
