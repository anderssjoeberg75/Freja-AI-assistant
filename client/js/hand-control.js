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
 * Calibration (Calibrate button in the Optics panel) measures the user's open-hand and
 * pinch finger distances and comfortable sweep range, and derives personal pinch
 * thresholds and cursor speed. Stored in localStorage (`freja_hand_calibration`).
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

    const CALIBRATION_KEY = 'freja_hand_calibration';

    // Pinch ratio = thumb-index tip distance / palm size. Hysteresis avoids flicker.
    // Defaults; calibration replaces them with per-user values (state.cfg).
    const DEFAULT_CFG = { pinchOn: 0.22, pinchOff: 0.38, sensitivity: 1.0 };
    const SENSITIVITY_MIN = 0.4;
    const SENSITIVITY_MAX = 3.0;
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
        cfg: { ...DEFAULT_CFG },      // active pinch thresholds + cursor sensitivity
        calib: null,                  // active calibration step sampler, see runCalibration
    };

    const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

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
        } catch (e) { /* keep defaults */ }
    };

    const syncSpeedSlider = () => {
        const slider = document.getElementById('range-hand-speed');
        const label = document.getElementById('hand-speed-value');
        if (slider) slider.value = String(state.cfg.sensitivity);
        if (label) label.textContent = `${state.cfg.sensitivity.toFixed(1)}x`;
    };

    const saveCfg = () => {
        try { localStorage.setItem(CALIBRATION_KEY, JSON.stringify(state.cfg)); } catch (e) { /* ignore */ }
        syncSpeedSlider();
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
        const palm = dist(lm[0], lm[9]) || 1e-6;
        const ratio = dist(lm[4], lm[8]) / palm;

        if (state.calib) {
            // Calibrating: only sample, never move the cursor or fire pointer events.
            state.calib.sample({ ratio, px, py });
            return;
        }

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
                const gain = (GAIN_SLOW + (GAIN_FAST - GAIN_SLOW) * t * t) * state.cfg.sensitivity;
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

        const wantPinch = state.pinched ? ratio < state.cfg.pinchOff : ratio < state.cfg.pinchOn;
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
            if (state.calib) state.calib.noHand();
            else handleNoHand();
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
        // A comfortable sweep at moderate speed (average gain ~2.2) should cross the screen once.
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
        // Release anything currently held before sampling.
        if (state.pinched) { state.pinched = false; onPinchEnd(); }
        state.hand = null;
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
        // Preview: apply immediately so the new values can be tried (even pinch-click Save).
        state.cfg = results.cfg;
        syncSpeedSlider();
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
            syncSpeedSlider();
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
        const reset = document.getElementById('btn-hand-reset');
        if (reset) {
            reset.addEventListener('click', () => {
                state.cfg = { ...DEFAULT_CFG };
                try { localStorage.removeItem(CALIBRATION_KEY); } catch (e) { /* ignore */ }
                syncSpeedSlider();
                log('calibration reset to defaults');
            });
        }
        syncSpeedSlider();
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
        loadCfg();
        initCalibrationUi();
        const chk = document.getElementById('chk-hand-control');
        if (!chk) return;
        chk.addEventListener('change', () => {
            if (chk.checked) { log('enabled - pinch thumb and index finger to grab'); enable(); }
            else { log('disabled'); disable(); }
        });
        let saved = false;
        try { saved = localStorage.getItem(STORAGE_KEY) === 'true'; } catch (e) { /* ignore */ }
        if (saved) { chk.checked = true; enable(); }
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    // feedLandmarks lets the gesture logic be exercised without a camera (debugging/tests).
    window.FrejaHandControl = {
        enable, disable, state, feedLandmarks: handleLandmarks,
        calibrate: runCalibration, computeCalibration,
    };
})();
