/**
 * Hand gesture pointer control for F.R.E.J.A.
 *
 * Tracks one hand in the Neural Optics webcam feed (#webcam-video) with MediaPipe
 * HandLandmarker and drives an on-screen HUD cursor with four key capabilities:
 *
 *   1. Direct Pointer Mode with Center-Box Scaling (default) or Relative Trackpad Mode:
 *      - "pointer" mode maps the middle region of the camera view (scaled by sensitivity)
 *        directly to 100% of the viewport using the index fingertip (landmark 8) + Lerp
 *        smoothing, so you never have to reach to the edges of the webcam frame.
 *      - "trackpad" mode moves the cursor relatively using palm motion with acceleration.
 *
 *   2. Magnetic "Snap-to-Button" with Hysteresis (50px snap-in / 100px unsnap):
 *      - When the cursor approaches within 50px of an interactive HUD control, it snaps
 *        magnetically to the control's center and stays locked until the hand moves more
 *        than 100px away. This prevents finger movement during a pinch from missing buttons.
 *
 *   3. Separate Gestures for Clicking vs. Window Dragging:
 *      - Pinch (thumb tip 4 + index tip 8) -> Clicks the snapped/hovered element (or drags
 *        range sliders / rotates the Dust Orb).
 *      - Closed Fist (all 4 fingers folded toward wrist 0) -> Grabs and drags HUD panels or
 *        modals anchored on the stable wrist landmark (landmark 0).
 *
 *   4. Live Cyan Hand Skeleton & FPS Overlay (#hand-skeleton-canvas):
 *      - Renders the 21 hand landmarks, skeleton connections, active center-box boundary,
 *        and live tracking FPS directly over the Neural Optics camera preview.
 */
(function () {
    'use strict';

    const MP_VERSION = '0.10.14';
    // Vendored copy first (works offline), CDN as fallback (e.g. a browser without wasm SIMD).
    const MP_BASES = [`/vendor/mediapipe-tasks-vision-${MP_VERSION}`, `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VERSION}`];
    const LOCAL_MODEL_URL = '/models/hand_landmarker.task';
    const CDN_MODEL_URL = 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task';

    const STORAGE_KEY = 'freja_hand_control';
    const CALIBRATION_KEY = 'freja_hand_calibration';
    const MODE_STORAGE_KEY = 'freja_hand_mode';
    const SNAP_STORAGE_KEY = 'freja_hand_snap';

    // Default pinch thresholds (thumb-index distance / palm size) + sensitivity multiplier.
    const DEFAULT_CFG = { pinchOn: 0.24, pinchOff: 0.38, sensitivity: 1.0 };
    const SENSITIVITY_MIN = 0.4;
    const SENSITIVITY_MAX = 3.0;
    const PINCH_FRAMES = 2;           // consecutive frames needed to change pinch state
    const FIST_FRAMES = 2;            // consecutive frames needed to change closed-fist state

    // Direct Pointer Mode (center-box scaling + Lerp smoothing)
    const POINTER_BASE_SENSITIVITY = 2.0; // 2.0 = middle 50% of camera maps to 100% of screen
    const POINTER_LERP = 0.22;            // EMA smoothing factor on screen coordinates

    // Magnetic Snap-to-Button with Hysteresis (50px snap / 100px unsnap)
    const SNAP_THRESHOLD = 50;
    const UNSNAP_THRESHOLD = 100;

    // Relative (trackpad-style) motion constants
    const HAND_SMOOTHING = 0.5;
    const DEADZONE = 0.0012;
    const GAIN_SLOW = 1.2;
    const GAIN_FAST = 4.5;
    const FAST_SPEED = 0.025;

    // Wrist-anchored fist dragging sensitivity
    const WRIST_LERP = 0.32;
    const FIST_DRAG_GAIN = 1.6;

    // Click & drag timing
    const DRAG_START_FRACTION = 0.02;
    const DRAG_START_MIN_PX = 36;
    const CLICK_MAX_MS = 1500;
    const PRESS_LOOKBACK_FRAMES = 4;
    const CLICKABLE = 'button, a, label, input, select, textarea, [role="button"], .hud-switch, .modal-close, .hud-btn-icon, .theme-choice-card, dust-orb';
    const SNAP_SELECTOR = 'button, a, select, input, textarea, [role="button"], .hud-switch, .modal-close, .hud-btn-icon, .theme-choice-card';
    const LOST_HAND_FRAMES = 6;

    // Standard MediaPipe 21-landmark hand skeleton connections
    const HAND_CONNECTIONS = [
        [0, 1], [1, 2], [2, 3], [3, 4],           // thumb
        [0, 5], [5, 6], [6, 7], [7, 8],           // index
        [5, 9], [9, 10], [10, 11], [11, 12],      // middle
        [9, 13], [13, 14], [14, 15], [15, 16],    // ring
        [13, 17], [0, 17], [17, 18], [18, 19], [19, 20], // pinky & palm base
    ];

    const state = {
        enabled: false,
        mode: 'pointer',              // 'pointer' (direct center-box) | 'trackpad' (relative palm)
        snapEnabled: true,            // magnetic button snap with hysteresis
        landmarker: null,
        loading: null,
        rafId: 0,
        lastVideoTime: -1,
        cursor: null,
        x: window.innerWidth / 2,
        y: window.innerHeight / 2,
        smoothed: { x: window.innerWidth / 2, y: window.innerHeight / 2 },
        hasPos: false,
        hand: null,                   // smoothed palm position {x, y} for trackpad mode
        wrist: null,                  // smoothed wrist position {x, y} for fist dragging
        pinched: false,
        pinchVotes: 0,
        fist: false,
        fistVotes: 0,
        fistDrag: null,               // { handle, win, x, y } active window drag via closed fist
        snappedElement: null,         // element currently locked by magnetic snap
        lostFrames: 0,
        press: null,                  // { target, x, y, t, moved, ix, iy }
        trail: [],                    // recent cursor positions
        hover: null,                  // clickable element currently under the cursor
        cfg: { ...DEFAULT_CFG },      // active pinch thresholds + cursor sensitivity
        calib: null,                  // active calibration step sampler
        fps: 0,
        frameCount: 0,
        lastFpsTime: performance.now(),
        lastDetectTime: 0,
        snapCache: [],
        snapCacheAt: 0,
    };

    const SNAP_CACHE_TTL_MS = 250;
    const IDLE_DETECT_INTERVAL_MS = 95; // ~10.5 Hz when no hand has been seen for >60 frames

    const invalidateSnapCache = () => {
        state.snapCacheAt = 0;
    };
    window.addEventListener('resize', invalidateSnapCache, { passive: true });

    const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
    const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

    const loadCfg = () => {
        try {
            const raw = JSON.parse(localStorage.getItem(CALIBRATION_KEY) || 'null');
            if (raw && raw.pinchOn > 0 && raw.pinchOff > raw.pinchOn && raw.sensitivity > 0) {
                state.cfg = {
                    pinchOn: raw.pinchOn,
                    pinchOff: raw.pinchOff,
                    sensitivity: clamp(raw.sensitivity, SENSITIVITY_MIN, SENSITIVITY_MAX),
                };
            }
            const savedMode = localStorage.getItem(MODE_STORAGE_KEY);
            if (savedMode === 'pointer' || savedMode === 'trackpad') {
                state.mode = savedMode;
            }
            const savedSnap = localStorage.getItem(SNAP_STORAGE_KEY);
            if (savedSnap !== null) {
                state.snapEnabled = savedSnap !== 'false';
            }
        } catch (e) { /* keep defaults */ }
    };

    const syncControlsUi = () => {
        const slider = document.getElementById('range-hand-speed');
        const label = document.getElementById('hand-speed-value');
        if (slider) slider.value = String(state.cfg.sensitivity);
        if (label) label.textContent = `${state.cfg.sensitivity.toFixed(1)}x`;

        const modeSelect = document.getElementById('select-hand-mode');
        if (modeSelect) modeSelect.value = state.mode;

        const snapChk = document.getElementById('chk-hand-snap');
        if (snapChk) snapChk.checked = state.snapEnabled;
    };

    const saveCfg = () => {
        try { localStorage.setItem(CALIBRATION_KEY, JSON.stringify(state.cfg)); } catch (e) { /* ignore */ }
        syncControlsUi();
    };

    const log = (msg, type = 'sys') => {
        console.log(`[HAND] ${msg}`);
        try { window.uiController?.writeLog?.(`HAND CONTROL: ${msg}`, type); } catch (e) { /* no HUD log */ }
    };

    const setStatus = (text) => {
        const el = document.getElementById('hand-control-status');
        if (el) el.textContent = text;
    };

    // ---------- cursor ----------

    const ensureCursor = () => {
        if (state.cursor) return state.cursor;
        const c = document.createElement('div');
        c.id = 'hand-cursor';
        c.className = 'hand-cursor';
        c.setAttribute('aria-hidden', 'true');
        document.body.appendChild(c);
        state.cursor = c;
        return c;
    };

    const renderCursor = (visible, lifted = false) => {
        const c = ensureCursor();
        c.classList.toggle('visible', visible);
        c.classList.toggle('lifted', lifted);
        c.classList.toggle('pinched', state.pinched);
        c.classList.toggle('fist', state.fist);
        c.classList.toggle('snapped', Boolean(state.snappedElement) && !state.fist);
        c.style.transform = `translate(${state.x}px, ${state.y}px)`;
    };

    // ---------- skeleton overlay on camera preview ----------

    const clearSkeletonCanvas = () => {
        const canvas = document.getElementById('hand-skeleton-canvas');
        if (!canvas) return;
        const ctx = canvas.getContext('2d');
        if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
    };

    const drawHandSkeleton = (lm) => {
        const canvas = document.getElementById('hand-skeleton-canvas');
        const video = document.getElementById('webcam-video');
        if (!canvas || !video) return;

        const w = video.videoWidth || canvas.clientWidth || 320;
        const h = video.videoHeight || canvas.clientHeight || 240;
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;

        const ctx = canvas.getContext('2d');
        if (!ctx) return;
        ctx.clearRect(0, 0, w, h);

        // Update FPS counter
        state.frameCount += 1;
        const now = performance.now();
        if (now - state.lastFpsTime >= 1000) {
            state.fps = state.frameCount;
            state.frameCount = 0;
            state.lastFpsTime = now;
        }

        // In pointer mode, draw the active center-box boundary so user sees the 100% screen zone
        if (state.mode === 'pointer') {
            const centerScale = POINTER_BASE_SENSITIVITY * state.cfg.sensitivity;
            const boxFraction = clamp(1 / centerScale, 0.2, 1.0);
            const bw = w * boxFraction;
            const bh = h * boxFraction;
            const bx = (w - bw) / 2;
            const by = (h - bh) / 2;
            ctx.save();
            ctx.strokeStyle = 'rgba(0, 240, 255, 0.28)';
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 4]);
            ctx.strokeRect(bx, by, bw, bh);
            ctx.restore();
        }

        if (!lm) return;

        // Draw skeleton connections (matching video coordinate space)
        ctx.save();
        ctx.strokeStyle = state.fist ? '#f59e0b' : (state.pinched ? '#10b981' : '#00f0ff');
        ctx.lineWidth = 2;
        ctx.beginPath();
        for (const [startIdx, endIdx] of HAND_CONNECTIONS) {
            const a = lm[startIdx];
            const b = lm[endIdx];
            if (!a || !b) continue;
            ctx.moveTo(a.x * w, a.y * h);
            ctx.lineTo(b.x * w, b.y * h);
        }
        ctx.stroke();

        // Draw all 21 landmarks
        for (let i = 0; i < lm.length; i++) {
            const pt = lm[i];
            const isTip = (i === 4 || i === 8);
            const isWrist = (i === 0);
            ctx.beginPath();
            ctx.arc(pt.x * w, pt.y * h, isTip ? 4.5 : (isWrist ? 4 : 2.5), 0, Math.PI * 2);
            if (state.fist && isWrist) {
                ctx.fillStyle = '#f59e0b';
            } else if (isTip) {
                ctx.fillStyle = state.pinched ? '#10b981' : '#ffffff';
            } else {
                ctx.fillStyle = '#00f0ff';
            }
            ctx.fill();
        }

        // Draw HUD telemetry badge in top-right corner
        const modeTag = state.fist
            ? 'FIST DRAG'
            : (state.pinched ? 'PINCH CLICK' : (state.snappedElement ? 'SNAP LOCK' : 'TRACKING'));
        ctx.font = '10px monospace';
        ctx.fillStyle = 'rgba(0, 0, 0, 0.65)';
        ctx.fillRect(6, 6, 132, 18);
        ctx.fillStyle = state.fist ? '#f59e0b' : '#00f0ff';
        ctx.fillText(`${modeTag} · ${state.fps} FPS`, 10, 18);
        ctx.restore();
    };

    // ---------- synthetic pointer events & magnetic snap ----------

    const targetAt = (x, y) => {
        let el = document.elementFromPoint(x, y) || document.body;
        while (el && el.shadowRoot) {
            const inner = el.shadowRoot.elementFromPoint(x, y);
            if (!inner || inner === el) break;
            el = inner;
        }
        return el;
    };

    const firePointer = (type, target, x, y, buttonsOverride = null) => {
        const pressed = type !== 'pointerup';
        const activeButtons = buttonsOverride !== null
            ? buttonsOverride
            : (pressed && (state.pinched || state.fist) ? 1 : 0);
        const init = {
            bubbles: true, cancelable: true, composed: true,
            clientX: x, clientY: y, screenX: x, screenY: y,
            pointerId: 77, pointerType: 'mouse', isPrimary: true,
            button: (type === 'pointermove') ? -1 : 0,
            buttons: activeButtons,
        };
        target.dispatchEvent(new PointerEvent(type, init));
        const mouseType = { pointerdown: 'mousedown', pointermove: 'mousemove', pointerup: 'mouseup' }[type];
        if (mouseType) target.dispatchEvent(new MouseEvent(mouseType, init));
    };

    const setHover = (el) => {
        if (el === state.hover) return;
        if (state.hover) state.hover.classList.remove('hand-hover');
        state.hover = el;
        if (el) el.classList.add('hand-hover');
    };

    const clearSnap = () => {
        if (state.snappedElement) {
            state.snappedElement.classList.remove('hand-snapped');
            state.snappedElement = null;
        }
    };

    const isElementSnapCandidate = (el) => {
        if (!el || !el.isConnected || el.disabled) return false;
        // Skip hidden inputs or elements inside closed modals/collapsed panels
        const modal = el.closest('.hud-modal');
        if (modal && !modal.classList.contains('active')) return false;
        const calib = el.closest('.hand-calibration');
        if (calib && !calib.classList.contains('active')) return false;
        const rect = el.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return false;
        if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
            return false;
        }
        return true;
    };

    /**
     * Magnetic Snap-to-Button with Hysteresis (50px snap-in / 100px unsnap).
     * Given raw/smoothed screen coordinates (rawX, rawY), returns the final (x, y) coordinates.
     */
    const applyMagneticSnap = (rawX, rawY) => {
        if (!state.snapEnabled || state.fist || (state.press && state.press.moved)) {
            clearSnap();
            return { x: rawX, y: rawY };
        }

        // 1. If already snapped to an element, stay locked until hand moves > UNSNAP_THRESHOLD (100px)
        if (state.snappedElement) {
            if (isElementSnapCandidate(state.snappedElement)) {
                const rect = state.snappedElement.getBoundingClientRect();
                const centerX = rect.left + rect.width / 2;
                const centerY = rect.top + rect.height / 2;
                const d = Math.hypot(rawX - centerX, rawY - centerY);
                if (d < UNSNAP_THRESHOLD) {
                    return { x: centerX, y: centerY };
                }
            }
            clearSnap();
        }

        // 2. Otherwise search for the closest interactive target within SNAP_THRESHOLD (50px)
        // Use a short-lived rect cache (250ms TTL) to avoid querying the entire DOM & forcing
        // layout reflows on every 60fps animation frame.
        const now = performance.now();
        if (!state.snapCacheAt || (now - state.snapCacheAt > SNAP_CACHE_TTL_MS)) {
            const nodes = document.querySelectorAll(SNAP_SELECTOR);
            const items = [];
            for (let i = 0; i < nodes.length; i++) {
                const el = nodes[i];
                if (!el || !el.isConnected || el.disabled) continue;
                if (el.tagName === 'INPUT' && el.type === 'range') continue;
                const modal = el.closest('.hud-modal');
                if (modal && !modal.classList.contains('active')) continue;
                const calib = el.closest('.hand-calibration');
                if (calib && !calib.classList.contains('active')) continue;
                const rect = el.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) continue;
                if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
                    continue;
                }
                items.push({
                    el,
                    centerX: rect.left + rect.width / 2,
                    centerY: rect.top + rect.height / 2,
                });
            }
            state.snapCache = items;
            state.snapCacheAt = now;
        }

        let closest = null;
        let minDist = SNAP_THRESHOLD;
        let snapX = rawX;
        let snapY = rawY;

        for (let i = 0; i < state.snapCache.length; i++) {
            const item = state.snapCache[i];
            if (!item.el.isConnected) continue;
            const d = Math.hypot(rawX - item.centerX, rawY - item.centerY);
            if (d < minDist) {
                minDist = d;
                closest = item.el;
                snapX = item.centerX;
                snapY = item.centerY;
            }
        }

        // Only run document.elementFromPoint once on the single winning candidate
        if (closest) {
            const hit = document.elementFromPoint(snapX, snapY);
            if (hit && (closest === hit || closest.contains(hit) || hit.contains(closest))) {
                state.snappedElement = closest;
                closest.classList.add('hand-snapped');
                return { x: snapX, y: snapY };
            }
        }

        return { x: rawX, y: rawY };
    };

    const clickableAt = (x, y) => {
        if (state.snappedElement && isElementSnapCandidate(state.snappedElement)) {
            return state.snappedElement;
        }
        const el = targetAt(x, y);
        const host = el.getRootNode && el.getRootNode().host;
        if (host && host.matches && host.matches(CLICKABLE)) return host;
        return el.closest ? el.closest(CLICKABLE) : null;
    };

    const flashClick = () => {
        const c = ensureCursor();
        c.classList.remove('clicked');
        void c.offsetWidth;                           // restart the animation
        c.classList.add('clicked');
    };

    // ---------- Closed Fist detection & Wrist-anchored Window Dragging ----------

    /**
     * Detects a Closed Fist gesture:
     * Checks if all 4 fingers (index 8/5, middle 12/9, ring 16/13, pinky 20/17) have their
     * tips folded closer to the wrist (0) than their MCP knuckles.
     * Also ensures it's not an open-hand pinch (where middle/ring/pinky remain extended).
     */
    const isClosedFist = (lm) => {
        if (!lm || lm.length < 21) return false;
        const wrist = lm[0];
        const fingers = [
            [8, 5],   // index tip vs index MCP
            [12, 9],  // middle tip vs middle MCP
            [16, 13], // ring tip vs ring MCP
            [20, 17], // pinky tip vs pinky MCP
        ];
        return fingers.every(([tipIdx, mcpIdx]) => dist(lm[tipIdx], wrist) < dist(lm[mcpIdx], wrist));
    };

    const findDraggableWindowHandle = (x, y) => {
        const el = targetAt(x, y);
        if (!el || el === document.body) return null;
        const modalContent = el.closest && el.closest('.hud-modal.active .modal-content, .hud-modal .modal-content');
        if (modalContent && modalContent.offsetParent !== null) {
            const header = modalContent.querySelector(':scope > .modal-header.drag-handle, :scope > .modal-header');
            if (header) return { win: modalContent, handle: header };
        }
        const panel = el.closest && el.closest('.hud-panel[id]');
        if (panel && panel.offsetParent !== null) {
            const header = panel.querySelector(':scope > .panel-header.drag-handle, :scope > .panel-header');
            if (header) return { win: panel, handle: header };
        }
        return null;
    };

    const onFistStart = (wristScreenX, wristScreenY) => {
        // Cancel any active pinch when transitioning into a fist
        if (state.pinched) {
            state.pinched = false;
            state.press = null;
        }
        clearSnap();

        const draggable = findDraggableWindowHandle(state.x, state.y);
        if (draggable) {
            const rect = draggable.handle.getBoundingClientRect();
            const startX = rect.left + Math.min(rect.width / 2, 60);
            const startY = rect.top + rect.height / 2;
            state.fistDrag = {
                win: draggable.win,
                handle: draggable.handle,
                px: startX,
                py: startY,
                lastWristX: wristScreenX,
                lastWristY: wristScreenY,
            };
            firePointer('pointerdown', draggable.handle, startX, startY, 1);
            log(`fist-grabbed #${draggable.win.id || 'modal'}`);
        } else {
            // Allow fist-dragging on the Dust Orb as well
            const target = targetAt(state.x, state.y);
            state.fistDrag = {
                win: null,
                handle: target,
                px: state.x,
                py: state.y,
                lastWristX: wristScreenX,
                lastWristY: wristScreenY,
            };
            firePointer('pointerdown', target, state.x, state.y, 1);
        }
    };

    const onFistMove = (wristScreenX, wristScreenY) => {
        if (!state.fistDrag) return;
        const dx = (wristScreenX - state.fistDrag.lastWristX) * FIST_DRAG_GAIN;
        const dy = (wristScreenY - state.fistDrag.lastWristY) * FIST_DRAG_GAIN;
        state.fistDrag.lastWristX = wristScreenX;
        state.fistDrag.lastWristY = wristScreenY;
        state.fistDrag.px += dx;
        state.fistDrag.py += dy;
        state.x = clamp(state.x + dx, 0, window.innerWidth - 1);
        state.y = clamp(state.y + dy, 0, window.innerHeight - 1);
        state.smoothed.x = state.x;
        state.smoothed.y = state.y;
        const moveTarget = state.fistDrag.win ? window : state.fistDrag.handle;
        firePointer('pointermove', moveTarget, state.fistDrag.px, state.fistDrag.py, 1);
    };

    const onFistEnd = () => {
        if (!state.fistDrag) return;
        const upTarget = state.fistDrag.win ? window : state.fistDrag.handle;
        firePointer('pointerup', upTarget, state.fistDrag.px, state.fistDrag.py, 0);
        state.fistDrag = null;
    };

    // ---------- Pinch click & slider interaction ----------

    const onPinchStart = () => {
        // If magnetically snapped to a button, keep the exact snapped center!
        if (state.snappedElement && isElementSnapCandidate(state.snappedElement)) {
            const rect = state.snappedElement.getBoundingClientRect();
            state.x = rect.left + rect.width / 2;
            state.y = rect.top + rect.height / 2;
        } else {
            // Otherwise snap back to where the cursor was just before fingers started closing
            const back = state.trail[Math.max(0, state.trail.length - 1 - PRESS_LOOKBACK_FRAMES)];
            if (back) { state.x = back.x; state.y = back.y; }
        }
        const target = state.snappedElement && isElementSnapCandidate(state.snappedElement)
            ? state.snappedElement
            : targetAt(state.x, state.y);
        state.press = {
            target, x: state.x, y: state.y, ix: state.x, iy: state.y,
            t: performance.now(), moved: false,
            snapped: Boolean(state.snappedElement),
        };
        firePointer('pointerdown', target, state.x, state.y, 1);
    };

    const onPinchEnd = () => {
        const press = state.press;
        state.press = null;
        if (!press) return;
        const target = press.target.isConnected ? press.target : targetAt(state.x, state.y);
        firePointer('pointerup', target, state.x, state.y, 0);
        const quick = performance.now() - press.t < CLICK_MAX_MS;
        const inOrb = press.target.getRootNode && press.target.getRootNode().host
            && press.target.getRootNode().host.localName === 'dust-orb';
        if (inOrb && !press.moved && quick) flashClick();
        if (!inOrb && !press.moved && quick && press.target.isConnected) {
            const clickable = (press.target.closest && press.target.closest(CLICKABLE)) || press.target;
            if (clickable.classList && clickable.classList.contains('hud-switch')) {
                const input = clickable.querySelector('input[type="checkbox"]');
                if (input) input.click();
                else clickable.click();
            } else {
                if (typeof clickable.focus === 'function' && clickable.matches('input, select, textarea')) {
                    clickable.focus();
                }
                clickable.click();
            }
            flashClick();
        }
    };

    // ---------- main landmark processing ----------

    const handleLandmarks = (lm) => {
        // Palm center for calibration & trackpad mode
        const ids = [0, 5, 9, 13, 17];
        const px = 1 - ids.reduce((sum, i) => sum + lm[i].x, 0) / ids.length;  // mirrored
        const py = ids.reduce((sum, i) => sum + lm[i].y, 0) / ids.length;
        const palm = dist(lm[0], lm[9]) || 1e-6;
        const rawPinchDist = dist(lm[4], lm[8]);
        const ratio = rawPinchDist / palm;

        if (state.calib) {
            state.calib.sample({ ratio, px, py });
            return;
        }

        if (!state.hasPos) {
            state.x = window.innerWidth / 2;
            state.y = window.innerHeight / 2;
            state.smoothed = { x: state.x, y: state.y };
            state.hasPos = true;
        }

        // Smooth wrist position for closed-fist window dragging (landmark 0 anchor)
        const rawWristX = (1 - lm[0].x) * window.innerWidth;
        const rawWristY = lm[0].y * window.innerHeight;
        if (!state.wrist) {
            state.wrist = { x: rawWristX, y: rawWristY };
        } else {
            state.wrist.x += (rawWristX - state.wrist.x) * WRIST_LERP;
            state.wrist.y += (rawWristY - state.wrist.y) * WRIST_LERP;
        }

        // 1. Check Closed Fist gesture first (separate gesture for window dragging)
        const fistNow = isClosedFist(lm);
        if (fistNow !== state.fist) {
            state.fistVotes += 1;
            if (state.fistVotes >= FIST_FRAMES) {
                state.fistVotes = 0;
                state.fist = fistNow;
                if (fistNow) onFistStart(state.wrist.x, state.wrist.y);
                else onFistEnd();
            }
        } else {
            state.fistVotes = 0;
        }

        if (state.fist) {
            onFistMove(state.wrist.x, state.wrist.y);
            setHover(null);
            renderCursor(true);
            return;
        }

        // 2. Cursor movement: Direct Pointer (center-box) vs Relative Trackpad
        if (state.mode === 'pointer') {
            // Track Index Finger Tip (landmark 8) in mirrored camera coordinates
            const tipX = 1 - lm[8].x;
            const tipY = lm[8].y;
            const centerScale = POINTER_BASE_SENSITIVITY * state.cfg.sensitivity;
            const normX = clamp((tipX - 0.5) * centerScale + 0.5, 0, 1);
            const normY = clamp((tipY - 0.5) * centerScale + 0.5, 0, 1);
            const targetX = normX * window.innerWidth;
            const targetY = normY * window.innerHeight;

            state.smoothed.x += (targetX - state.smoothed.x) * POINTER_LERP;
            state.smoothed.y += (targetY - state.smoothed.y) * POINTER_LERP;

            // If pinched on a locked button, keep cursor still so click never slips off
            if (state.press && state.press.snapped && !state.press.moved) {
                // Keep state.x / state.y locked on the snapped button
            } else {
                const snapped = applyMagneticSnap(state.smoothed.x, state.smoothed.y);
                state.x = clamp(snapped.x, 0, window.innerWidth - 1);
                state.y = clamp(snapped.y, 0, window.innerHeight - 1);
            }
        } else {
            // Relative Trackpad Mode (palm center)
            if (!state.hand) {
                state.hand = { x: px, y: py };
            } else {
                const hx = state.hand.x + (px - state.hand.x) * HAND_SMOOTHING;
                const hy = state.hand.y + (py - state.hand.y) * HAND_SMOOTHING;
                const dx = hx - state.hand.x;
                const dy = hy - state.hand.y;
                state.hand = { x: hx, y: hy };
                const speed = Math.hypot(dx, dy);
                if (speed > DEADZONE) {
                    const t = Math.min(1, speed / FAST_SPEED);
                    const gain = (GAIN_SLOW + (GAIN_FAST - GAIN_SLOW) * t * t) * state.cfg.sensitivity;
                    const mx = dx * window.innerWidth * gain;
                    const my = dy * window.innerHeight * gain;
                    const press = state.press;
                    if (press && !press.moved) {
                        press.ix += mx;
                        press.iy += my;
                        const threshold = Math.max(DRAG_START_MIN_PX, window.innerWidth * DRAG_START_FRACTION);
                        if (!press.snapped && Math.hypot(press.ix - press.x, press.iy - press.y) > threshold) {
                            press.moved = true;
                            state.smoothed.x = press.ix;
                            state.smoothed.y = press.iy;
                        }
                    } else {
                        state.smoothed.x = clamp(state.smoothed.x + mx, 0, window.innerWidth - 1);
                        state.smoothed.y = clamp(state.smoothed.y + my, 0, window.innerHeight - 1);
                    }
                    const snapped = applyMagneticSnap(state.smoothed.x, state.smoothed.y);
                    state.x = clamp(snapped.x, 0, window.innerWidth - 1);
                    state.y = clamp(snapped.y, 0, window.innerHeight - 1);
                }
            }
        }

        // 3. Pinch detection (thumb tip 4 + index tip 8)
        const wantPinch = state.pinched
            ? (ratio < state.cfg.pinchOff || rawPinchDist < 0.065)
            : (ratio < state.cfg.pinchOn || rawPinchDist < 0.048);

        if (wantPinch !== state.pinched) {
            state.pinchVotes += 1;
            if (state.pinchVotes >= PINCH_FRAMES) {
                state.pinchVotes = 0;
                state.pinched = wantPinch;
                if (wantPinch) onPinchStart(); else onPinchEnd();
            }
        } else {
            state.pinchVotes = 0;
        }

        state.trail.push({ x: state.x, y: state.y });
        if (state.trail.length > PRESS_LOOKBACK_FRAMES + 2) state.trail.shift();

        if (state.press && state.press.moved) {
            const t = state.press.target.isConnected ? state.press.target : targetAt(state.x, state.y);
            firePointer('pointermove', t, state.x, state.y, 1);
        }
        setHover(state.press ? null : clickableAt(state.x, state.y));
        renderCursor(true);
    };

    const handleNoHand = () => {
        state.lostFrames += 1;
        if (state.lostFrames < LOST_HAND_FRAMES) return;
        if (state.pinched) {
            state.pinched = false;
            onPinchEnd();
        }
        if (state.fist) {
            state.fist = false;
            onFistEnd();
        }
        state.hand = null;
        state.wrist = null;
        state.trail = [];
        clearSnap();
        setHover(null);
        clearSkeletonCanvas();
        renderCursor(state.hasPos, true);
    };

    const loop = () => {
        if (!state.enabled) return;
        state.rafId = requestAnimationFrame(loop);

        const video = document.getElementById('webcam-video');
        if (!state.landmarker || !video || !video.srcObject || video.readyState < 2) {
            setStatus('Waiting for camera…');
            if (state.cursor) renderCursor(false);
            return;
        }
        if (video.currentTime === state.lastVideoTime) return;
        const nowMs = performance.now();
        // Adaptive idle frame-pacing: when no hand has been visible for >60 frames,
        // throttle MediaPipe inference to ~10.5 Hz to save GPU/CPU for the Dust Orb,
        // and immediately resume full 60fps tracking the instant a hand appears.
        if (state.lostFrames > 60 && (nowMs - state.lastDetectTime < IDLE_DETECT_INTERVAL_MS)) {
            return;
        }
        state.lastVideoTime = video.currentTime;
        state.lastDetectTime = nowMs;

        let result;
        try {
            result = state.landmarker.detectForVideo(video, nowMs);
        } catch (e) {
            console.warn('[HAND] Detection failed:', e);
            return;
        }
        const hand = result && result.landmarks && result.landmarks[0];
        if (hand) {
            state.lostFrames = 0;
            handleLandmarks(hand);
            drawHandSkeleton(hand);
            if (state.fist) {
                setStatus('Fist: Dragging window');
            } else if (state.pinched) {
                setStatus('Pinch: Clicking');
            } else if (state.snappedElement) {
                setStatus('Locked on button (Pinch to click)');
            } else {
                setStatus('Tracking hand');
            }
        } else {
            setStatus('No hand in view');
            if (state.calib) state.calib.noHand();
            else handleNoHand();
        }
    };

    const loadLandmarker = () => {
        if (state.landmarker) return Promise.resolve(state.landmarker);
        if (state.loading) return state.loading;
        setStatus('Loading hand model…');
        state.loading = (async () => {
            let vision = null;
            let fileset = null;
            let lastLibErr = null;
            for (const base of MP_BASES) {
                try {
                    vision = await import(`${base}/vision_bundle.mjs`);
                    fileset = await vision.FilesetResolver.forVisionTasks(`${base}/wasm`);
                    console.log(`[MEDIAPIPE] Tasks Vision loaded from ${base}`);
                    break;
                } catch (libErr) {
                    lastLibErr = libErr;
                    console.warn(`[MEDIAPIPE] Could not load Tasks Vision from ${base}:`, libErr);
                }
            }
            if (!fileset) throw lastLibErr || new Error('MediaPipe Tasks Vision unavailable');
            const create = (modelAssetPath, delegate) => vision.HandLandmarker.createFromOptions(fileset, {
                baseOptions: { modelAssetPath, delegate },
                runningMode: 'VIDEO',
                numHands: 1,
                minHandDetectionConfidence: 0.6,
                minHandPresenceConfidence: 0.6,
                minTrackingConfidence: 0.5,
            });
            // Prefer locally bundled model (/models/hand_landmarker.task), fallback to CDN
            for (const modelUrl of [LOCAL_MODEL_URL, CDN_MODEL_URL]) {
                try {
                    state.landmarker = await create(modelUrl, 'GPU');
                    log(`hand model loaded (${modelUrl === LOCAL_MODEL_URL ? 'local GPU' : 'CDN GPU'})`);
                    return state.landmarker;
                } catch (gpuErr) {
                    try {
                        state.landmarker = await create(modelUrl, 'CPU');
                        log(`hand model loaded (${modelUrl === LOCAL_MODEL_URL ? 'local CPU' : 'CDN CPU'})`);
                        return state.landmarker;
                    } catch (cpuErr) {
                        console.warn(`[HAND] Could not load model from ${modelUrl}:`, cpuErr);
                    }
                }
            }
            throw new Error('Failed to initialize HandLandmarker from local and CDN sources');
        })();
        state.loading.catch(() => { state.loading = null; });
        return state.loading;
    };

    // ---------- calibration ----------

    const median = (arr) => {
        const a = [...arr].sort((x, y) => x - y);
        return a.length ? a[Math.floor(a.length / 2)] : NaN;
    };
    const percentile = (arr, p) => {
        const a = [...arr].sort((x, y) => x - y);
        return a.length ? a[Math.min(a.length - 1, Math.floor(a.length * p))] : NaN;
    };

    const CALIBRATION_STEPS = [
        {
            key: 'open', seconds: 2, settle: 0.4,
            title: 'Step 1 of 3 - Open hand',
            text: 'Hold your hand open and relaxed in front of the camera, palm facing it.',
        },
        {
            key: 'pinch', seconds: 2, settle: 0.6,
            title: 'Step 2 of 3 - Pinch',
            text: 'Press your thumb and index fingertip together and hold the pinch.',
        },
        {
            key: 'range', seconds: 4, settle: 0.3,
            title: 'Step 3 of 3 - Movement range',
            text: 'Slowly move your hand from as far left to as far right as feels comfortable, a couple of times.',
        },
    ];

    let overlay = null;
    let previousCfg = null;

    const buildOverlay = () => {
        if (overlay) return overlay;
        overlay = document.createElement('div');
        overlay.id = 'hand-calibration';
        overlay.className = 'hand-calibration';
        overlay.innerHTML = `
            <div class="hand-calibration-card glass-morphic" role="dialog" aria-labelledby="hand-calib-title">
                <h2 id="hand-calib-title">HAND CONTROL CALIBRATION</h2>
                <p class="hand-calib-step"></p>
                <p class="hand-calib-text"></p>
                <div class="hand-calib-progress"><div class="hand-calib-bar"></div></div>
                <p class="hand-calib-live"></p>
                <div class="hand-calib-actions">
                    <button type="button" class="hand-calib-btn hand-calib-retry" hidden>Retry</button>
                    <button type="button" class="hand-calib-btn hand-calib-save" hidden>Save</button>
                    <button type="button" class="hand-calib-btn hand-calib-cancel">Cancel</button>
                </div>
            </div>`;
        document.body.appendChild(overlay);
        return overlay;
    };

    const ui = (sel) => buildOverlay().querySelector(sel);

    const showStep = (step) => {
        ui('.hand-calib-step').textContent = step.title;
        ui('.hand-calib-text').textContent = step.text;
        ui('.hand-calib-bar').style.width = '0%';
        ui('.hand-calib-live').textContent = 'Waiting for your hand...';
        ui('.hand-calib-retry').hidden = true;
        ui('.hand-calib-save').hidden = true;
    };

    /** Samples one step; resolves with the samples once enough time with a visible hand passed. */
    const sampleStep = (step) => new Promise((resolve, reject) => {
        const samples = [];
        let handTime = 0;
        let last = performance.now();
        state.calib = {
            sample: ({ ratio, px, py }) => {
                const now = performance.now();
                handTime += Math.min(0.1, (now - last) / 1000);
                last = now;
                if (handTime >= step.settle) samples.push({ ratio, px, py });
                const pct = Math.min(100, (handTime / (step.seconds + step.settle)) * 100);
                ui('.hand-calib-bar').style.width = `${pct}%`;
                ui('.hand-calib-live').textContent = step.key === 'range'
                    ? `Hand position: ${Math.round(px * 100)}%`
                    : `Finger gap: ${ratio.toFixed(2)}`;
                if (handTime >= step.seconds + step.settle) {
                    state.calib = null;
                    resolve(samples);
                }
            },
            noHand: () => {
                last = performance.now();
                ui('.hand-calib-live').textContent = 'No hand in view - hold it in front of the camera.';
            },
            cancel: () => { state.calib = null; reject(new Error('cancelled')); },
        };
    });

    /** Turns raw samples into pinch thresholds and a cursor sensitivity. */
    const computeCalibration = (measured) => {
        const open = median(measured.open.map((s) => s.ratio));
        const pinch = median(measured.pinch.map((s) => s.ratio));
        const xs = measured.range.map((s) => s.px);
        const range = percentile(xs, 0.95) - percentile(xs, 0.05);
        if (!Number.isFinite(open) || !Number.isFinite(pinch) || !Number.isFinite(range)) {
            return { error: 'Not enough hand samples were captured. Keep your hand in view and try again.' };
        }
        if (open - pinch < 0.15) {
            return {
                error: `Open hand (${open.toFixed(2)}) and pinch (${pinch.toFixed(2)}) were too similar. ` +
                    'Spread your fingers more in step 1 and touch the fingertips fully in step 2.',
            };
        }
        if (range < 0.08) {
            return { error: 'The hand barely moved in step 3. Sweep it further from left to right.' };
        }
        const gap = open - pinch;
        const sensitivity = clamp(1 / (range * 2.2), SENSITIVITY_MIN, SENSITIVITY_MAX);
        return {
            open, pinch, range,
            cfg: {
                pinchOn: pinch + gap * 0.35,
                pinchOff: pinch + gap * 0.6,
                sensitivity: Math.round(sensitivity * 10) / 10,
            },
        };
    };

    const closeOverlay = () => {
        if (state.calib) state.calib.cancel();
        if (overlay) overlay.classList.remove('active');
    };

    const runCalibration = async () => {
        if (!state.enabled) {
            const chk = document.getElementById('chk-hand-control');
            if (chk) chk.checked = true;
            await enable();
            if (!state.enabled) return;
        }
        if (state.calib) state.calib.cancel();
        if (state.pinched) { state.pinched = false; onPinchEnd(); }
        if (state.fist) { state.fist = false; onFistEnd(); }
        state.hand = null;
        clearSnap();
        setHover(null);
        renderCursor(false);

        if (!previousCfg) previousCfg = { ...state.cfg };
        buildOverlay().classList.add('active');
        log('calibration started');

        let results;
        try {
            const measured = {};
            for (const step of CALIBRATION_STEPS) {
                showStep(step);
                measured[step.key] = await sampleStep(step);
            }
            results = computeCalibration(measured);
        } catch (e) {
            if (e.message !== 'cancelled') log(`calibration failed (${e.message})`, 'err');
            return;
        }

        ui('.hand-calib-bar').style.width = '100%';
        ui('.hand-calib-retry').hidden = false;
        if (results.error) {
            ui('.hand-calib-step').textContent = 'Calibration not usable';
            ui('.hand-calib-text').textContent = results.error;
            ui('.hand-calib-live').textContent = '';
            return;
        }
        state.cfg = results.cfg;
        syncControlsUi();
        ui('.hand-calib-step').textContent = 'Calibration complete';
        ui('.hand-calib-text').textContent =
            'The new settings are active now - try moving and pinching, then save or retry.';
        ui('.hand-calib-live').textContent =
            `Open hand ${results.open.toFixed(2)} | pinch ${results.pinch.toFixed(2)} | ` +
            `pinch threshold ${results.cfg.pinchOn.toFixed(2)}/${results.cfg.pinchOff.toFixed(2)} | ` +
            `speed ${results.cfg.sensitivity.toFixed(1)}x`;
        ui('.hand-calib-save').hidden = false;
    };

    const initCalibrationUi = () => {
        buildOverlay();
        ui('.hand-calib-cancel').addEventListener('click', () => {
            if (previousCfg) state.cfg = previousCfg;
            previousCfg = null;
            syncControlsUi();
            closeOverlay();
            log('calibration cancelled');
        });
        ui('.hand-calib-retry').addEventListener('click', () => {
            if (previousCfg) state.cfg = { ...previousCfg };
            runCalibration();
        });
        ui('.hand-calib-save').addEventListener('click', () => {
            previousCfg = null;
            saveCfg();
            closeOverlay();
            log(`calibration saved (pinch ${state.cfg.pinchOn.toFixed(2)}/${state.cfg.pinchOff.toFixed(2)}, speed ${state.cfg.sensitivity.toFixed(1)}x)`);
        });

        const btn = document.getElementById('btn-hand-calibrate');
        if (btn) btn.addEventListener('click', () => runCalibration());

        const slider = document.getElementById('range-hand-speed');
        if (slider) {
            slider.addEventListener('input', () => {
                state.cfg.sensitivity = clamp(parseFloat(slider.value) || 1, SENSITIVITY_MIN, SENSITIVITY_MAX);
                saveCfg();
            });
        }

        const modeSelect = document.getElementById('select-hand-mode');
        if (modeSelect) {
            modeSelect.addEventListener('change', () => {
                state.mode = modeSelect.value === 'trackpad' ? 'trackpad' : 'pointer';
                state.hand = null;
                try { localStorage.setItem(MODE_STORAGE_KEY, state.mode); } catch (e) { /* ignore */ }
                log(`tracking mode switched to ${state.mode.toUpperCase()}`);
            });
        }

        const snapChk = document.getElementById('chk-hand-snap');
        if (snapChk) {
            snapChk.addEventListener('change', () => {
                state.snapEnabled = snapChk.checked;
                if (!state.snapEnabled) clearSnap();
                try { localStorage.setItem(SNAP_STORAGE_KEY, String(state.snapEnabled)); } catch (e) { /* ignore */ }
                log(`magnetic button snap ${state.snapEnabled ? 'ON' : 'OFF'}`);
            });
        }

        const reset = document.getElementById('btn-hand-reset');
        if (reset) {
            reset.addEventListener('click', () => {
                state.cfg = { ...DEFAULT_CFG };
                state.mode = 'pointer';
                state.snapEnabled = true;
                try {
                    localStorage.removeItem(CALIBRATION_KEY);
                    localStorage.removeItem(MODE_STORAGE_KEY);
                    localStorage.removeItem(SNAP_STORAGE_KEY);
                } catch (e) { /* ignore */ }
                syncControlsUi();
                log('calibration reset to defaults');
            });
        }
        syncControlsUi();
    };

    // ---------- public on/off ----------

    const enable = async () => {
        if (state.enabled) return;
        state.enabled = true;
        try { localStorage.setItem(STORAGE_KEY, 'true'); } catch (e) { /* ignore */ }
        document.body.classList.add('hand-control-on');
        const cam = document.getElementById('select-camera');
        if (cam && cam.value === 'off') log('select a camera in the optics panel to start tracking', 'warn');
        try {
            await loadLandmarker();
        } catch (e) {
            log(`could not load the hand model (${e.message || e})`, 'err');
            setStatus('Hand model failed to load');
            disable();
            return;
        }
        if (state.enabled) loop();
    };

    const disable = () => {
        state.enabled = false;
        try { localStorage.setItem(STORAGE_KEY, 'false'); } catch (e) { /* ignore */ }
        cancelAnimationFrame(state.rafId);
        if (state.pinched) { state.pinched = false; onPinchEnd(); }
        if (state.fist) { state.fist = false; onFistEnd(); }
        state.hand = null;
        state.wrist = null;
        state.trail = [];
        clearSnap();
        setHover(null);
        clearSkeletonCanvas();
        document.body.classList.remove('hand-control-on');
        if (state.cursor) renderCursor(false);
        setStatus('Off');
        const chk = document.getElementById('chk-hand-control');
        if (chk) chk.checked = false;
    };

    const init = () => {
        loadCfg();
        initCalibrationUi();
        const chk = document.getElementById('chk-hand-control');
        if (!chk) return;
        chk.addEventListener('change', () => {
            if (chk.checked) {
                log('enabled - point with index finger, pinch to click, make a fist to drag windows');
                enable();
            } else {
                log('disabled');
                disable();
            }
        });
        let saved = false;
        try { saved = localStorage.getItem(STORAGE_KEY) === 'true'; } catch (e) { /* ignore */ }
        if (saved) { chk.checked = true; enable(); }
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    // feedLandmarks lets the gesture logic be exercised without a camera (debugging/tests).
    window.FrejaHandControl = {
        enable,
        disable,
        state,
        feedLandmarks: handleLandmarks,
        calibrate: runCalibration,
        computeCalibration,
        isClosedFist,
        applyMagneticSnap,
    };
})();
