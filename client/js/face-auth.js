/**
 * Biometric Face Recognition & HUD Lock for F.R.E.J.A.
 *
 * Uses MediaPipe FaceLandmarker (/models/face_landmarker.task) on the active #webcam-video feed
 * to extract a pose-normalized 3D facial geometry vector and compare it against the operator's
 * enrolled reference signature via cosine similarity.
 *
 * Features:
 *   - Enroll Face (#btn-face-enroll): Captures the operator's face from the active camera and
 *     persists the normalized 3D landmark signature locally + in the backend database.
 *   - Live Recognition Status (#face-auth-status): Displays real-time match confidence.
 *   - Biometric Face Lock (#chk-face-lock): Opt-in security overlay (#face-auth-overlay) that
 *     locks the HUD when the operator is absent and unlocks automatically upon face verification.
 */
(function () {
    'use strict';

    const MP_VERSION = '0.10.14';
    // Vendored copy first (works offline), CDN as fallback (e.g. a browser without wasm SIMD).
    const MP_BASES = [`/vendor/mediapipe-tasks-vision-${MP_VERSION}`, `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VERSION}`];
    const LOCAL_FACE_MODEL = '/models/face_landmarker.task';
    const CDN_FACE_MODEL = 'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task';

    const STORAGE_REF_KEY = 'freja_face_reference';
    const STORAGE_LOCK_KEY = 'freja_face_lock_enabled';

    // Key structural facial indices from MediaPipe's 468/478 canonical face mesh
    // (eye corners, nose bridge/tip, brow arches, cheekbones, mouth corners, chin, jawline)
    const KEY_INDICES = [
        1, 4, 6, 10, 33, 61, 70, 105, 133, 152, 159, 145, 168, 197, 234,
        263, 291, 300, 334, 362, 386, 374, 454,
    ];

    const MATCH_THRESHOLD = 0.92;     // cosine similarity threshold on centered/scaled descriptor
    const ABSENCE_LOCK_MS = 12000;    // lock after 12s without seeing verified operator when lock mode is ON
    const CHECK_INTERVAL_MS = 400;    // active scan rate when locked or unverified
    const VERIFIED_IDLE_INTERVAL_MS = 1500; // relaxed scan rate when operator is already verified & HUD is unlocked

    const state = {
        landmarker: null,
        loading: null,
        reference: null,              // { label: 'Anders', vector: [...], enrolledAt }
        lockEnabled: false,
        isLocked: false,
        verified: false,
        similarity: 0,
        lastVerifiedAt: Date.now(),
        timerId: 0,
        overlay: null,
    };

    const log = (msg, type = 'sys') => {
        console.log(`[FACE-AUTH] ${msg}`);
        try { window.uiController?.writeLog?.(`FACE AUTH: ${msg}`, type); } catch (e) {}
    };

    const setStatus = (text, verified = false) => {
        const el = document.getElementById('face-auth-status');
        if (!el) return;
        el.textContent = text;
        el.style.color = verified ? 'var(--color-primary)' : '';
    };

    /**
     * Converts raw 478 MediaPipe face landmarks into a translation- and scale-invariant
     * feature vector anchored at the nose tip (landmark 1) and scaled by inter-ocular distance
     * (distance between outer eye corners 33 and 263).
     */
    const extractNormalizedDescriptor = (landmarks) => {
        if (!landmarks || landmarks.length < 468) return null;
        const nose = landmarks[1];
        const leftEye = landmarks[33];
        const rightEye = landmarks[263];
        const iod = Math.hypot(
            leftEye.x - rightEye.x,
            leftEye.y - rightEye.y,
            (leftEye.z || 0) - (rightEye.z || 0)
        ) || 1e-4;

        const vec = [];
        for (const idx of KEY_INDICES) {
            const pt = landmarks[idx];
            if (!pt) continue;
            vec.push(
                (pt.x - nose.x) / iod,
                (pt.y - nose.y) / iod,
                ((pt.z || 0) - (nose.z || 0)) / iod
            );
        }
        return vec;
    };

    /**
     * Computes cosine similarity and normalized L2 match score between two face descriptors.
     */
    const compareDescriptors = (vecA, vecB) => {
        if (!vecA || !vecB || vecA.length !== vecB.length || vecA.length === 0) return 0;
        let dot = 0;
        let normA = 0;
        let normB = 0;
        let sqDiff = 0;
        for (let i = 0; i < vecA.length; i++) {
            const a = vecA[i];
            const b = vecB[i];
            dot += a * b;
            normA += a * a;
            normB += b * b;
            const d = a - b;
            sqDiff += d * d;
        }
        const denom = Math.sqrt(normA) * Math.sqrt(normB);
        if (!denom) return 0;
        const cosine = dot / denom;
        const rmsDiff = Math.sqrt(sqDiff / vecA.length);
        // Combine cosine similarity with RMS geometry consistency
        const geomScore = Math.max(0, 1 - rmsDiff * 1.15);
        return Math.max(0, Math.min(1, cosine * 0.65 + geomScore * 0.35));
    };

    const loadFaceLandmarker = () => {
        if (state.landmarker) return Promise.resolve(state.landmarker);
        if (state.loading) return state.loading;
        setStatus('Loading Face ID model…');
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
            const create = (modelAssetPath, delegate) => vision.FaceLandmarker.createFromOptions(fileset, {
                baseOptions: { modelAssetPath, delegate },
                runningMode: 'VIDEO',
                numFaces: 1,
                minFaceDetectionConfidence: 0.55,
                minFacePresenceConfidence: 0.55,
                minTrackingConfidence: 0.5,
            });
            for (const url of [LOCAL_FACE_MODEL, CDN_FACE_MODEL]) {
                try {
                    state.landmarker = await create(url, 'GPU');
                    return state.landmarker;
                } catch (e1) {
                    try {
                        state.landmarker = await create(url, 'CPU');
                        return state.landmarker;
                    } catch (e2) {
                        console.warn(`[FACE-AUTH] Failed loading from ${url}:`, e2);
                    }
                }
            }
            throw new Error('Could not initialize MediaPipe FaceLandmarker');
        })();
        state.loading.catch(() => { state.loading = null; });
        return state.loading;
    };

    const ensureCameraActive = async () => {
        const video = document.getElementById('webcam-video');
        if (video && video.srcObject && video.readyState >= 2 && !(window.FrejaCamera && window.FrejaCamera.isScreenShare)) {
            return video;
        }
        if (window.FrejaCamera && typeof window.FrejaCamera.startCamera === 'function') {
            try {
                await window.FrejaCamera.startCamera();
                return video;
            } catch (e) {
                console.warn('[FACE-AUTH] FrejaCamera.startCamera failed:', e);
            }
        }
        if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
            try {
                const stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 } } });
                if (video) {
                    video.srcObject = stream;
                    await video.play().catch(() => {});
                }
                return video;
            } catch (err) {
                console.warn('[FACE-AUTH] getUserMedia failed:', err);
            }
        }
        return video;
    };

    const ensureLockOverlay = () => {
        if (state.overlay) return state.overlay;
        const el = document.createElement('div');
        el.id = 'face-auth-overlay';
        el.className = 'face-auth-overlay';
        el.innerHTML = `
            <div class="face-auth-card glass-morphic" id="face-auth-card">
                <div class="face-auth-header">
                    <div class="face-auth-reticle" id="face-auth-lock-icon">
                        <i class="fa-solid fa-lock"></i>
                    </div>
                    <h2 id="face-auth-lock-title">SYSTEM LOCKED</h2>
                </div>
                
                <div class="face-auth-viewport">
                    <video id="face-auth-video-feed" autoplay playsinline muted></video>
                    <div class="face-auth-scanline"></div>
                    <div class="face-auth-bracket face-auth-bracket-tl"></div>
                    <div class="face-auth-bracket face-auth-bracket-tr"></div>
                    <div class="face-auth-bracket face-auth-bracket-bl"></div>
                    <div class="face-auth-bracket face-auth-bracket-br"></div>
                </div>

                <p id="face-auth-lock-msg">Look at the camera to unlock F.R.E.J.A. Neural Interface</p>
                <div class="face-auth-confidence" id="face-auth-lock-score">SCANNING FOR BIOMETRIC SIGNATURE...</div>
                
                <form id="face-auth-manual-form" style="display: flex; gap: 6px; margin-top: 8px; justify-content: center;">
                    <input type="password" id="face-auth-manual-token" class="hud-input" autocomplete="off"
                           placeholder="Access token" aria-label="Access token for manual unlock" style="min-width: 180px;">
                    <button type="submit" id="btn-face-unlock-bypass" class="hud-btn btn-secondary">
                        <i class="fa-solid fa-unlock-keyhole"></i> Manual Unlock
                    </button>
                </form>
                <div id="face-auth-manual-error" class="face-auth-confidence" style="display: none; color: #ff3b30;"></div>
            </div>
        `;
        document.body.appendChild(el);
        // Manual unlock needs Freja's access token, verified by the server (#58). It no longer
        // switches the lock off permanently either.
        el.querySelector('#face-auth-manual-form').addEventListener('submit', async (e) => {
            e.preventDefault();
            const input = document.getElementById('face-auth-manual-token');
            const errEl = document.getElementById('face-auth-manual-error');
            const token = (input && input.value || '').trim();
            if (!token) return;
            try {
                const res = await fetch('/api/auth/verify-unlock', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ access_token: token })
                });
                if (res.ok) {
                    if (input) input.value = '';
                    if (errEl) errEl.style.display = 'none';
                    unlockHud('manual unlock with access token');
                } else {
                    if (errEl) {
                        errEl.textContent = res.status === 429 ? 'TOO MANY ATTEMPTS - TRY AGAIN LATER' : 'ACCESS DENIED';
                        errEl.style.display = 'block';
                    }
                    log('manual unlock refused', 'warn');
                }
            } catch (err) {
                if (errEl) { errEl.textContent = 'UNLOCK CHECK FAILED'; errEl.style.display = 'block'; }
            }
        });
        state.overlay = el;
        return el;
    };

    // While locked, everything except the lock overlay is inert: no focus, no Tab+Enter into
    // the query box, no clicks (#58). Voice and tool execution are gated in app.js/ui-tools.js.
    const setPageInert = (inert) => {
        for (const child of Array.from(document.body.children)) {
            if (child.id === 'face-auth-overlay') continue;
            if (inert) child.setAttribute('inert', '');
            else child.removeAttribute('inert');
        }
    };

    const lockHud = async () => {
        if (state.isLocked) return;
        state.isLocked = true;
        const overlay = ensureLockOverlay();
        const card = document.getElementById('face-auth-card');
        if (card) card.classList.remove('verified');
        const icon = document.getElementById('face-auth-lock-icon');
        if (icon) icon.innerHTML = '<i class="fa-solid fa-lock"></i>';
        const title = document.getElementById('face-auth-lock-title');
        if (title) title.textContent = 'SYSTEM LOCKED';
        overlay.classList.add('active');
        setPageInert(true);

        // Connect camera stream to lock screen viewport
        const video = await ensureCameraActive();
        const feedVideo = document.getElementById('face-auth-video-feed');
        if (feedVideo && video && video.srcObject) {
            feedVideo.srcObject = video.srcObject;
            feedVideo.play().catch(() => {});
        }

        log('HUD locked (awaiting biometric face verification)', 'warn');
    };

    const unlockHud = (reason = 'face verified') => {
        if (!state.isLocked) return;
        const card = document.getElementById('face-auth-card');
        const icon = document.getElementById('face-auth-lock-icon');
        const title = document.getElementById('face-auth-lock-title');
        const score = document.getElementById('face-auth-lock-score');

        if (card) card.classList.add('verified');
        if (icon) icon.innerHTML = '<i class="fa-solid fa-unlock"></i>';
        if (title) title.textContent = 'SYSTEM UNLOCKED';
        if (score) score.textContent = `IDENTITY VERIFIED: ${state.reference?.label || 'ANDERS'} (ACCESS GRANTED)`;

        if (window.soundSynth) window.soundSynth.playNotify();

        setTimeout(() => {
            state.isLocked = false;
            setPageInert(false);
            if (state.overlay) state.overlay.classList.remove('active');
            log(`HUD unlocked (${reason})`);
        }, 1200);
    };

    const loadStoredReference = async () => {
        try {
            const localRaw = JSON.parse(localStorage.getItem(STORAGE_REF_KEY) || 'null');
            if (localRaw && Array.isArray(localRaw.vector) && localRaw.vector.length > 0) {
                state.reference = localRaw;
            }
        } catch (e) {}

        try {
            const res = await fetch('/api/optics/face-reference');
            if (res.ok) {
                const data = await res.json();
                if (data.enrolled && Array.isArray(data.vector) && data.vector.length > 0) {
                    state.reference = {
                        label: data.label || 'Anders',
                        vector: data.vector,
                        enrolledAt: data.enrolled_at,
                    };
                    try { localStorage.setItem(STORAGE_REF_KEY, JSON.stringify(state.reference)); } catch (e) {}
                }
            }
        } catch (e) {}

        if (state.reference) {
            setStatus(`Enrolled (${state.reference.label || 'Anders'})`);
        } else {
            setStatus('Not enrolled');
        }
    };

    const enrollCurrentFace = async () => {
        const video = await ensureCameraActive();
        if (!video || !video.srcObject || video.readyState < 2 || (window.FrejaCamera && window.FrejaCamera.isScreenShare)) {
            log('activate a webcam in Neural Optics first to enroll your face', 'warn');
            setStatus('Start webcam first');
            return false;
        }
        try {
            const lm = await loadFaceLandmarker();
            const result = lm.detectForVideo(video, performance.now());
            const face = result && result.faceLandmarks && result.faceLandmarks[0];
            if (!face) {
                log('no face detected in camera view — look directly into the webcam', 'warn');
                setStatus('No face in view');
                return false;
            }
            const vec = extractNormalizedDescriptor(face);
            if (!vec) {
                setStatus('Could not extract landmarks');
                return false;
            }
            state.reference = {
                label: 'Anders',
                vector: vec,
                enrolledAt: Date.now(),
            };
            try { localStorage.setItem(STORAGE_REF_KEY, JSON.stringify(state.reference)); } catch (e) {}
            try {
                await fetch('/api/optics/face-reference', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ label: 'Anders', vector: vec, threshold: MATCH_THRESHOLD }),
                });
            } catch (e) {}

            state.verified = true;
            state.lastVerifiedAt = Date.now();
            setStatus('Face ID Enrolled & Verified (100%)', true);
            log('biometric face signature enrolled for Anders');
            if (window.soundSynth) window.soundSynth.playNotify();
            startLoop();
            return true;
        } catch (err) {
            console.error('[FACE-AUTH] Enrollment error:', err);
            setStatus('Enrollment failed');
            return false;
        }
    };

    const verifyTick = async () => {
        if (!state.reference) return;
        const now = Date.now();
        // Adaptive throttling: when operator is verified and HUD is unlocked, check every 1.5s instead of 400ms
        if (state.verified && !state.isLocked && (now - state.lastVerifiedAt < VERIFIED_IDLE_INTERVAL_MS)) {
            return;
        }
        const video = document.getElementById('webcam-video');
        if (!video || !video.srcObject || video.readyState < 2 || (window.FrejaCamera && window.FrejaCamera.isScreenShare)) {
            // No usable camera while the lock is on: turning the webcam off must not keep the
            // HUD open forever, so treat it like an absent face (#58).
            state.verified = false;
            if (state.lockEnabled && !state.isLocked && (Date.now() - state.lastVerifiedAt > ABSENCE_LOCK_MS)) {
                lockHud();
            }
            return;
        }
        try {
            const lm = await loadFaceLandmarker();
            const result = lm.detectForVideo(video, performance.now());
            const face = result && result.faceLandmarks && result.faceLandmarks[0];
            if (face) {
                const vec = extractNormalizedDescriptor(face);
                const score = compareDescriptors(vec, state.reference.vector);
                state.similarity = score;
                const pct = Math.round(score * 100);
                if (score >= MATCH_THRESHOLD) {
                    state.verified = true;
                    state.lastVerifiedAt = Date.now();
                    setStatus(`Verified: ${state.reference.label} (${pct}%)`, true);
                    if (state.isLocked) unlockHud(`Verified ${pct}%`);
                } else {
                    state.verified = false;
                    setStatus(`Unknown face (${pct}%)`, false);
                    const scoreEl = document.getElementById('face-auth-lock-score');
                    if (scoreEl) scoreEl.textContent = `UNRECOGNIZED SUBJECT (${pct}%)`;
                }
            } else {
                state.verified = false;
                if (state.lockEnabled && !state.isLocked && (Date.now() - state.lastVerifiedAt > ABSENCE_LOCK_MS)) {
                    lockHud();
                }
            }
        } catch (e) {
            // Ignore transient frame timing errors
        }
    };

    const startLoop = () => {
        if (state.timerId) return;
        state.timerId = window.setInterval(verifyTick, CHECK_INTERVAL_MS);
    };

    const init = async () => {
        try {
            state.lockEnabled = localStorage.getItem(STORAGE_LOCK_KEY) === 'true';
        } catch (e) {}

        const chkLock = document.getElementById('chk-face-lock');
        if (chkLock) {
            chkLock.checked = state.lockEnabled;
            chkLock.addEventListener('change', async () => {
                state.lockEnabled = chkLock.checked;
                try { localStorage.setItem(STORAGE_LOCK_KEY, String(state.lockEnabled)); } catch (e) {}
                if (state.lockEnabled) {
                    if (!state.reference) {
                        const ok = await enrollCurrentFace();
                        if (!ok) {
                            chkLock.checked = false;
                            state.lockEnabled = false;
                            try { localStorage.setItem(STORAGE_LOCK_KEY, 'false'); } catch (e) {}
                            return;
                        }
                    }
                    state.lastVerifiedAt = Date.now();
                    startLoop();
                    log('Biometric Face Lock ENABLED');
                } else {
                    unlockHud('Face Lock disabled');
                    log('Biometric Face Lock DISABLED');
                }
            });
        }

        const btnEnroll = document.getElementById('btn-face-enroll');
        if (btnEnroll) {
            btnEnroll.addEventListener('click', () => enrollCurrentFace());
        }

        const btnLockNow = document.getElementById('btn-face-lock-now');
        if (btnLockNow) {
            btnLockNow.addEventListener('click', () => {
                if (!state.reference) {
                    log('enroll your face first before locking the HUD', 'warn');
                    setStatus('Enroll face first');
                    return;
                }
                lockHud();
                startLoop();
            });
        }

        const btnHudQuickLock = document.getElementById('btn-hud-face-lock');
        if (btnHudQuickLock) {
            btnHudQuickLock.addEventListener('click', async () => {
                if (!state.reference) {
                    log('enroll your face first before locking the HUD', 'warn');
                    const ok = await enrollCurrentFace();
                    if (!ok) return;
                }
                lockHud();
                startLoop();
            });
        }

        await loadStoredReference();
        if (state.reference) startLoop();
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    window.FrejaFaceAuth = {
        state,
        enrollCurrentFace,
        extractNormalizedDescriptor,
        compareDescriptors,
        lockHud,
        unlockHud,
    };
})();

