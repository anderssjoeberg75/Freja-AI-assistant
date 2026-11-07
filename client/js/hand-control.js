/**
 * Hand gesture pointer control.
 *
 * Tracks one hand in the Neural Optics webcam feed (#webcam-video) with MediaPipe
 * HandLandmarker and drives an on-screen cursor with it:
 *
 *   - Move the hand            -> the cursor moves like on a trackpad: relative to the
 *                                 hand's motion, with acceleration (slow = precise, fast =
 *                                 crosses even an ultrawide screen). Mirrored like a selfie.
 *                                 Taking the hand out of view and back "lifts" it, so the
 *                                 cursor stays put - just like lifting a mouse.
 *   - Pinch thumb + index tip  -> "grab": a pointerdown at the cursor. Keep pinching and
 *                                 move to drag (panel/modal headers via window-drag.js).
 *   - Release the pinch        -> pointerup. A short pinch without movement is a click.
 *
 * The camera itself is owned by camera.js; this module only reads frames from the video
 * element while the "Hand control" switch is on and the scanner is running. The MediaPipe
 * library and model are lazy-loaded the first time hand control is enabled.
 */
(function () {
    'use strict';

    const MP_VERSION = '0.10.14';
    const MP_BASE = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VERSION}`;
    const MODEL_URL = 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task';
    const STORAGE_KEY = 'freja_hand_control';

    // Pinch ratio = thumb-index tip distance / palm size. Hysteresis avoids flicker.
    const DEFAULT_PINCH_ON = 0.22;
    const DEFAULT_PINCH_OFF = 0.38;
    const CAL_KEY = 'freja_hand_calibration';
    const PINCH_FRAMES = 3;           // consecutive frames needed to change pinch state
    // Relative (trackpad-style) motion. Per-frame hand movement, in normalised camera
    // units, is scaled by the viewport size times a speed-dependent gain.
    const HAND_SMOOTHING = 0.5;       // EMA on the tracked palm position (higher = snappier)
    const DEADZONE = 0.0012;          // ignore sub-jitter movement per frame
    const GAIN_SLOW = 1.2;            // precision gain for slow movements
    const GAIN_FAST = 4.5;            // gain for fast sweeps
    const FAST_SPEED = 0.025;         // per-frame movement treated as "fast"
    // Pinch-and-release = click. While pinched the cursor is locked in place until the
    // hand clearly moves (DRAG_START_FRACTION of the viewport width); only then it becomes
    // a drag. A pinch held longer than CLICK_MAX_MS without dragging is not a click.
    const DRAG_START_FRACTION = 0.02;
    const DRAG_START_MIN_PX = 40;
    const CLICK_MAX_MS = 1500;
    // Fingers closing nudge the palm before the pinch registers; the press uses the
    // cursor position from this many frames earlier.
    const PRESS_LOOKBACK_FRAMES = 4;
    const CLICKABLE = 'button, a, label, input, select, textarea, [role="button"], .modal-close, .hud-btn-icon, dust-orb';
    const LOST_HAND_FRAMES = 6;

    const state = {
        enabled: false,
        landmarker: null,
        loading: null,
        rafId: 0,
        lastVideoTime: -1,
        cursor: null,
        x: window.innerWidth / 2,
        y: window.innerHeight / 2,
        hasPos: false,
        hand: null,                   // smoothed palm position {x, y}, null when lifted
        pinched: false,
        pinchVotes: 0,
        lostFrames: 0,
        press: null,                  // { target, x, y, t, moved, ix, iy }
        trail: [],                    // recent cursor positions (for PRESS_LOOKBACK_FRAMES)
        hover: null,                  // clickable element currently under the cursor
        // Per-user calibration (see runCalibration): pinch thresholds and a cursor-speed multiplier.
        cal: { pinchOn: DEFAULT_PINCH_ON, pinchOff: DEFAULT_PINCH_OFF, gainScale: 1 },
        sampler: null,                // when set, receives {ratio, px, py} for every tracked frame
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
        c.style.transform = `translate(${state.x}px, ${state.y}px)`;
    };

    // ---------- synthetic pointer events ----------

    // Descend into open shadow roots so synthetic events reach the real element, e.g. the
    // canvas inside <dust-orb>, whose pointer listeners an event on the host never reaches.
    const targetAt = (x, y) => {
        let el = document.elementFromPoint(x, y) || document.body;
        while (el && el.shadowRoot) {
            const inner = el.shadowRoot.elementFromPoint(x, y);
            if (!inner || inner === el) break;
            el = inner;
        }
        return el;
    };

    const firePointer = (type, target, x, y) => {
        const pressed = type !== 'pointerup';
        const init = {
            bubbles: true, cancelable: true, composed: true,
            clientX: x, clientY: y, screenX: x, screenY: y,
            pointerId: 77, pointerType: 'mouse', isPrimary: true,
            button: (type === 'pointermove') ? -1 : 0,
            buttons: pressed && state.pinched ? 1 : 0,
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

    const clickableAt = (x, y) => {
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

    const onPinchStart = () => {
        // Snap back to where the cursor was just before the fingers started closing.
        const back = state.trail[Math.max(0, state.trail.length - 1 - PRESS_LOOKBACK_FRAMES)];
        if (back) { state.x = back.x; state.y = back.y; }
        const target = targetAt(state.x, state.y);
        state.press = {
            target, x: state.x, y: state.y, ix: state.x, iy: state.y,
            t: performance.now(), moved: false,
        };
        firePointer('pointerdown', target, state.x, state.y);
    };

    const onPinchEnd = () => {
        const press = state.press;
        state.press = null;
        if (!press) return;
        // Like real pointer capture: the release goes to the element that was grabbed, so
        // widgets that track their own drag (e.g. the orb's rotation) always see it end.
        const target = press.target.isConnected ? press.target : targetAt(state.x, state.y);
        firePointer('pointerup', target, state.x, state.y);
        const quick = performance.now() - press.t < CLICK_MAX_MS;
        const inOrb = press.target.getRootNode && press.target.getRootNode().host
            && press.target.getRootNode().host.localName === 'dust-orb';
        if (inOrb && !press.moved && quick) flashClick();   // orb fires its own orb-click
        if (!inOrb && !press.moved && quick && press.target.isConnected) {
            const clickable = (press.target.closest && press.target.closest(CLICKABLE)) || press.target;
            if (typeof clickable.focus === 'function' && clickable.matches('input, select, textarea')) clickable.focus();
            clickable.click();
            flashClick();
        }
    };

    // ---------- tracking ----------

    const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

    const handleLandmarks = (lm) => {
        // Anchor on the palm centre (wrist + finger knuckles): it barely moves when the
        // fingers pinch, so grabbing doesn't make the cursor jump.
        const ids = [0, 5, 9, 13, 17];
        const px = 1 - ids.reduce((sum, i) => sum + lm[i].x, 0) / ids.length;  // mirrored
        const py = ids.reduce((sum, i) => sum + lm[i].y, 0) / ids.length;

        if (!state.hasPos) {
            state.x = window.innerWidth / 2;
            state.y = window.innerHeight / 2;
            state.hasPos = true;
        }
        if (!state.hand) {
            state.hand = { x: px, y: py };            // hand (re)appeared: no jump
        } else {
            const hx = state.hand.x + (px - state.hand.x) * HAND_SMOOTHING;
            const hy = state.hand.y + (py - state.hand.y) * HAND_SMOOTHING;
            const dx = hx - state.hand.x;
            const dy = hy - state.hand.y;
            state.hand = { x: hx, y: hy };
            const speed = Math.hypot(dx, dy);
            if (speed > DEADZONE) {
                const t = Math.min(1, speed / FAST_SPEED);
                const gain = (GAIN_SLOW + (GAIN_FAST - GAIN_SLOW) * t * t) * state.cal.gainScale;
                const mx = dx * window.innerWidth * gain;
                const my = dy * window.innerHeight * gain;
                const press = state.press;
                if (press && !press.moved) {
                    // Locked while pinched: accumulate the intended motion and only start
                    // dragging once it clearly exceeds the threshold.
                    press.ix += mx;
                    press.iy += my;
                    const threshold = Math.max(DRAG_START_MIN_PX, window.innerWidth * DRAG_START_FRACTION);
                    if (Math.hypot(press.ix - press.x, press.iy - press.y) > threshold) {
                        press.moved = true;
                        state.x = press.ix;
                        state.y = press.iy;
                    }
                } else {
                    state.x += mx;
                    state.y += my;
                }
                state.x = Math.min(window.innerWidth - 1, Math.max(0, state.x));
                state.y = Math.min(window.innerHeight - 1, Math.max(0, state.y));
            }
        }

        const palm = dist(lm[0], lm[9]) || 1e-6;
        const ratio = dist(lm[4], lm[8]) / palm;
        if (state.sampler) state.sampler({ ratio, px, py });
        const wantPinch = state.pinched ? ratio < state.cal.pinchOff : ratio < state.cal.pinchOn;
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
            firePointer('pointermove', t, state.x, state.y);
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
        state.hand = null;                            // "lifted": cursor keeps its place
        state.trail = [];
        setHover(null);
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
        state.lastVideoTime = video.currentTime;

        let result;
        try {
            result = state.landmarker.detectForVideo(video, performance.now());
        } catch (e) {
            console.warn('[HAND] Detection failed:', e);
            return;
        }
        const hand = result && result.landmarks && result.landmarks[0];
        if (hand) {
            state.lostFrames = 0;
            setStatus(state.pinched ? 'Grabbing' : 'Tracking hand');
            handleLandmarks(hand);
        } else {
            setStatus('No hand in view');
            handleNoHand();
        }
    };

    const loadLandmarker = () => {
        if (state.landmarker) return Promise.resolve(state.landmarker);
        if (state.loading) return state.loading;
        setStatus('Loading hand model…');
        state.loading = (async () => {
            const vision = await import(`${MP_BASE}/vision_bundle.mjs`);
            const fileset = await vision.FilesetResolver.forVisionTasks(`${MP_BASE}/wasm`);
            const create = (delegate) => vision.HandLandmarker.createFromOptions(fileset, {
                baseOptions: { modelAssetPath: MODEL_URL, delegate },
                runningMode: 'VIDEO',
                numHands: 1,
                minHandDetectionConfidence: 0.6,
                minHandPresenceConfidence: 0.6,
                minTrackingConfidence: 0.5,
            });
            try {
                state.landmarker = await create('GPU');
            } catch (e) {
                console.warn('[HAND] GPU delegate unavailable, falling back to CPU:', e);
                state.landmarker = await create('CPU');
            }
            log('hand model loaded');
            return state.landmarker;
        })();
        state.loading.catch(() => { state.loading = null; });
        return state.loading;
    };


    // ---------- calibration ----------

    const median = (a) => { const b = [...a].sort((x, y) => x - y); return b[Math.floor(b.length / 2)]; };
    const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

    // Pure: turns the samples collected in the three calibration steps into settings.
    //   open/closed: arrays of thumb-index/palm ratios; xs/ys: palm positions while reaching.
    // Returns null when the data is unusable (e.g. no visible difference between open and pinch).
    const computeCalibration = ({ open, closed, xs, ys }) => {
        if (!open || !closed || open.length < 10 || closed.length < 10) return null;
        const o = median(open);
        const c = median(closed);
        if (!(o > c * 1.6) || o - c < 0.15) return null;
        const pinchOn = clamp(c + (o - c) * 0.35, 0.08, 0.35);
        const pinchOff = clamp(c + (o - c) * 0.65, pinchOn + 0.08, 0.6);
        let gainScale = 1;
        if (xs && ys && xs.length >= 10) {
            const span = (v) => Math.max(...v) - Math.min(...v);
            // Current gain maps a reach of ~1/GAIN_SLOW of the frame onto the whole screen;
            // scale it so the user's own comfortable reach covers the screen instead.
            const reach = Math.max(span(xs), span(ys) * (window.innerWidth / window.innerHeight));
            if (reach > 0.05) gainScale = clamp((1 / GAIN_SLOW) / reach, 0.6, 2.5);
        }
        return { pinchOn, pinchOff, gainScale };
    };

    const loadCalibration = () => {
        try {
            const c = JSON.parse(localStorage.getItem(CAL_KEY) || 'null');
            if (c && [c.pinchOn, c.pinchOff, c.gainScale].every(Number.isFinite)) state.cal = c;
        } catch (e) { /* keep defaults */ }
    };

    const resetCalibration = () => {
        state.cal = { pinchOn: DEFAULT_PINCH_ON, pinchOff: DEFAULT_PINCH_OFF, gainScale: 1 };
        try { localStorage.removeItem(CAL_KEY); } catch (e) { /* ignore */ }
        log('calibration reset to defaults');
    };

    const showCalOverlay = () => {
        let el = document.getElementById('hand-cal-overlay');
        if (!el) {
            el = document.createElement('div');
            el.id = 'hand-cal-overlay';
            el.className = 'hand-cal-overlay';
            el.setAttribute('role', 'status');
            document.body.appendChild(el);
        }
        el.style.display = 'flex';
        return el;
    };

    let calibrating = false;

    const runCalibration = async () => {
        if (calibrating) return null;
        if (!state.enabled) { setStatus('Turn hand control on first'); return null; }
        calibrating = true;
        const overlay = showCalOverlay();
        const data = { open: [], closed: [], xs: [], ys: [] };
        const steps = [
            { text: 'Hold your hand open and relaxed in front of the camera', secs: 3, key: 'open' },
            { text: 'Now pinch thumb and index finger together and hold', secs: 3, key: 'closed' },
            { text: 'Open your hand and move it around as far as is comfortable', secs: 5, key: 'reach' },
        ];
        const wasPinched = state.pinched;
        try {
            for (const step of steps) {
                const until = performance.now() + step.secs * 1000;
                state.sampler = ({ ratio, px, py }) => {
                    if (step.key === 'reach') { data.xs.push(px); data.ys.push(py); }
                    else data[step.key].push(ratio);
                };
                while (performance.now() < until) {
                    overlay.textContent = `${step.text}  (${Math.ceil((until - performance.now()) / 1000)})`;
                    await new Promise((r) => setTimeout(r, 100));
                }
                state.sampler = null;
            }
            const result = computeCalibration(data);
            if (!result) {
                overlay.textContent = 'Calibration failed - keep your hand in view and try again';
                log('calibration failed: not enough clear open/pinch samples', 'err');
            } else {
                state.cal = result;
                try { localStorage.setItem(CAL_KEY, JSON.stringify(result)); } catch (e) { /* ignore */ }
                overlay.textContent = 'Calibration saved';
                log(`calibrated: pinch on ${result.pinchOn.toFixed(2)} / off ${result.pinchOff.toFixed(2)}, speed x${result.gainScale.toFixed(2)}`);
            }
            await new Promise((r) => setTimeout(r, 1500));
            return result;
        } finally {
            state.sampler = null;
            overlay.style.display = 'none';
            calibrating = false;
            // Samples are taken while the user pinches, which may have fired a click; do not leave a press stuck.
            if (!wasPinched && state.pinched && !state.press) state.pinched = false;
        }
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
        state.hand = null;
        state.trail = [];
        setHover(null);
        document.body.classList.remove('hand-control-on');
        if (state.cursor) renderCursor(false);
        setStatus('Off');
        const chk = document.getElementById('chk-hand-control');
        if (chk) chk.checked = false;
    };

    const init = () => {
        const chk = document.getElementById('chk-hand-control');
        if (!chk) return;
        chk.addEventListener('change', () => {
            if (chk.checked) { log('enabled - pinch thumb and index finger to grab'); enable(); }
            else { log('disabled'); disable(); }
        });
        loadCalibration();
        const calBtn = document.getElementById('btn-hand-calibrate');
        if (calBtn) calBtn.addEventListener('click', () => runCalibration());
        const calReset = document.getElementById('btn-hand-calibrate-reset');
        if (calReset) calReset.addEventListener('click', resetCalibration);
        let saved = false;
        try { saved = localStorage.getItem(STORAGE_KEY) === 'true'; } catch (e) { /* ignore */ }
        if (saved) { chk.checked = true; enable(); }
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    // feedLandmarks lets the gesture logic be exercised without a camera (debugging/tests).
    window.FrejaHandControl = { enable, disable, state, feedLandmarks: handleLandmarks, runCalibration, resetCalibration, computeCalibration };
})();
