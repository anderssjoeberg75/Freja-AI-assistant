/**
 * Hand gesture pointer control.
 *
 * Tracks one hand in the Neural Optics webcam feed (#webcam-video) with MediaPipe
 * HandLandmarker and drives an on-screen cursor with it:
 *
 *   - Move the hand            -> the cursor follows (mirrored, like a selfie view).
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
    const PINCH_ON = 0.28;
    const PINCH_OFF = 0.42;
    const PINCH_FRAMES = 2;           // consecutive frames needed to change pinch state
    // Only the central part of the camera frame maps to the screen, so the corners are
    // reachable without moving the hand out of view.
    const FRAME_MARGIN = 0.15;
    const SMOOTHING = 0.35;           // EMA factor for cursor position (higher = snappier)
    const CLICK_MAX_MOVE_PX = 25;
    const CLICK_MAX_MS = 450;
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
        pinched: false,
        pinchVotes: 0,
        lostFrames: 0,
        press: null,                  // { target, x, y, t, moved }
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

    const renderCursor = (visible) => {
        const c = ensureCursor();
        c.classList.toggle('visible', visible);
        c.classList.toggle('pinched', state.pinched);
        c.style.transform = `translate(${state.x}px, ${state.y}px)`;
    };

    // ---------- synthetic pointer events ----------

    const targetAt = (x, y) => document.elementFromPoint(x, y) || document.body;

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

    const onPinchStart = () => {
        const target = targetAt(state.x, state.y);
        state.press = { target, x: state.x, y: state.y, t: performance.now(), moved: false };
        firePointer('pointerdown', target, state.x, state.y);
    };

    const onPinchEnd = () => {
        const press = state.press;
        state.press = null;
        if (!press) return;
        const target = targetAt(state.x, state.y);
        firePointer('pointerup', target, state.x, state.y);
        const quick = performance.now() - press.t < CLICK_MAX_MS;
        if (!press.moved && quick && press.target.isConnected) {
            const clickable = press.target.closest('button, a, label, input, select, [role="button"]') || press.target;
            if (typeof clickable.focus === 'function' && clickable.matches('input, select, textarea')) clickable.focus();
            clickable.click();
        }
    };

    // ---------- tracking ----------

    const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

    const handleLandmarks = (lm) => {
        // Cursor anchor: midpoint between thumb tip (4) and index tip (8), which stays put
        // while pinching, unlike the index tip alone.
        const ax = (lm[4].x + lm[8].x) / 2;
        const ay = (lm[4].y + lm[8].y) / 2;
        const span = 1 - 2 * FRAME_MARGIN;
        const nx = Math.min(1, Math.max(0, ((1 - ax) - FRAME_MARGIN) / span));  // mirrored
        const ny = Math.min(1, Math.max(0, (ay - FRAME_MARGIN) / span));
        const tx = nx * window.innerWidth;
        const ty = ny * window.innerHeight;

        if (!state.hasPos) {
            state.x = tx; state.y = ty; state.hasPos = true;
        } else {
            state.x += (tx - state.x) * SMOOTHING;
            state.y += (ty - state.y) * SMOOTHING;
        }

        const palm = dist(lm[0], lm[9]) || 1e-6;
        const ratio = dist(lm[4], lm[8]) / palm;
        const wantPinch = state.pinched ? ratio < PINCH_OFF : ratio < PINCH_ON;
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

        if (state.press) {
            if (Math.hypot(state.x - state.press.x, state.y - state.press.y) > CLICK_MAX_MOVE_PX) {
                state.press.moved = true;
            }
            firePointer('pointermove', targetAt(state.x, state.y), state.x, state.y);
        }
        renderCursor(true);
    };

    const handleNoHand = () => {
        state.lostFrames += 1;
        if (state.lostFrames < LOST_HAND_FRAMES) return;
        if (state.pinched) {
            state.pinched = false;
            onPinchEnd();
        }
        state.hasPos = false;
        renderCursor(false);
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
        state.hasPos = false;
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
        let saved = false;
        try { saved = localStorage.getItem(STORAGE_KEY) === 'true'; } catch (e) { /* ignore */ }
        if (saved) { chk.checked = true; enable(); }
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    // feedLandmarks lets the gesture logic be exercised without a camera (debugging/tests).
    window.FrejaHandControl = { enable, disable, state, feedLandmarks: handleLandmarks };
})();
