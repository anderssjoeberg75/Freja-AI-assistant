/**
 * F.R.E.J.A. - JARVIS Holographic Core & Technical Reticle Visualizer (<jarvis-orb>)
 *
 * Hybrid 3D WebGL (Three.js) volumetric plasma sphere + HiDPI 2D Canvas precision
 * concentric HUD reticle rings, amber/gold telemetry segments, dotted flank arcs,
 * optical crosshairs, and symmetrical audio-reactive waveform equalizer.
 */

(() => {
    'use strict';

    const STATES = ['idle', 'listening', 'thinking', 'speaking', 'agitated'];
    const ALIAS = {
        alert: 'agitated',
        error: 'agitated',
        talking: 'speaking',
        processing: 'thinking',
        waiting: 'idle',
        sleeping: 'idle',
        standby: 'idle'
    };

    const clamp = (v, min = 0, max = 1) => Math.max(min, Math.min(max, Number(v) || 0));
    const lerp = (a, b, t) => a + (b - a) * t;
    const TAU = Math.PI * 2;

    function hslToRgb(hDeg, s, l) {
        const h = (((hDeg % 360) + 360) % 360) / 360;
        const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
        const p = 2 * l - q;
        const hue2rgb = (t) => {
            let tt = t;
            if (tt < 0) tt += 1;
            if (tt > 1) tt -= 1;
            if (tt < 1 / 6) return p + (q - p) * 6 * tt;
            if (tt < 1 / 2) return q;
            if (tt < 2 / 3) return p + (q - p) * (2 / 3 - tt) * 6;
            return p;
        };
        return [
            Math.round(hue2rgb(h + 1 / 3) * 255),
            Math.round(hue2rgb(h) * 255),
            Math.round(hue2rgb(h - 1 / 3) * 255)
        ];
    }

    function rgbaStr(rgb, a) {
        return `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, ${clamp(a, 0, 1).toFixed(3)})`;
    }

    // Pre-defined technical arc segments for the concentric JARVIS rings
    const OUTER_TELEMETRY_SEGMENTS = [
        { start: -0.42, len: 0.52, w: 6.5, kind: 'primary' },
        { start: 0.18, len: 0.24, w: 7.5, kind: 'amber' },
        { start: 0.50, len: 0.68, w: 4.5, kind: 'secondary' },
        { start: 1.28, len: 0.35, w: 6.0, kind: 'primary' },
        { start: 1.72, len: 0.20, w: 7.5, kind: 'amber' },
        { start: 2.02, len: 0.76, w: 5.5, kind: 'primary' },
        { start: 2.86, len: 0.22, w: 8.0, kind: 'amber' },
        { start: 3.16, len: 0.44, w: 4.0, kind: 'secondary' },
        { start: 3.68, len: 0.58, w: 6.5, kind: 'primary' },
        { start: 4.35, len: 0.18, w: 7.0, kind: 'amber' },
        { start: 4.62, len: 0.88, w: 5.0, kind: 'secondary' }
    ];

    const MID_BRACKET_SEGMENTS = [
        { start: 0.10, len: 0.85, w: 3.8, bright: true },
        { start: 1.12, len: 0.48, w: 2.5, bright: false },
        { start: 1.78, len: 0.92, w: 4.2, bright: true },
        { start: 2.88, len: 0.55, w: 2.5, bright: false },
        { start: 3.60, len: 0.95, w: 3.8, bright: true },
        { start: 4.75, len: 0.62, w: 2.8, bright: false },
        { start: 5.52, len: 0.58, w: 4.0, bright: true }
    ];

    const INNER_COLLAR_SEGMENTS = [
        { start: -0.25, len: 1.05, w: 3.0 },
        { start: 1.05, len: 0.80, w: 2.2 },
        { start: 2.10, len: 1.15, w: 3.2 },
        { start: 3.50, len: 0.75, w: 2.2 },
        { start: 4.50, len: 1.25, w: 3.0 }
    ];

    class JarvisOrb extends HTMLElement {
        static get observedAttributes() {
            return ['state', 'hue', 'energy', 'light'];
        }

        constructor() {
            super();
            this._state = 'idle';
            this._hue = 194; // Authentic JARVIS electric cyan-blue
            this._light = 0.88;
            this._energy = 0.55;
            this._voice = 0;
            this._smoothVoice = 0;
            this._pulse = 0;
            this._paused = false;
            this._spectrum = new Float32Array(32);
            this._smoothSpectrum = new Float32Array(32);
            this._pointer = { x: 0, y: 0, tx: 0, ty: 0 };
            this._modes = { listen: 0, think: 0, speak: 0, alert: 0 };
            this._rafId = 0;
            this._startTime = performance.now();
            this._lastTime = this._startTime;
            this._fpsFrames = 0;
            this._fpsLast = this._startTime;
            this._fps = 60;
            this._particleCount = 16000;

            this._shadow = this.attachShadow({ mode: 'open' });
            this._shadow.innerHTML = `
                <style>
                    :host {
                        display: block;
                        position: relative;
                        width: 100%;
                        height: 100%;
                        user-select: none;
                        cursor: pointer;
                        background: transparent;
                    }
                    .stage {
                        position: relative;
                        width: 100%;
                        height: 100%;
                        overflow: visible;
                    }
                    canvas {
                        position: absolute;
                        inset: 0;
                        width: 100%;
                        height: 100%;
                        display: block;
                        pointer-events: none;
                    }
                    .hud-2d {
                        z-index: 3;
                    }
                    .core-gl {
                        z-index: 2;
                    }
                </style>
                <div class="stage" id="stage">
                    <canvas class="core-gl" id="core-gl"></canvas>
                    <canvas class="hud-2d" id="hud-2d"></canvas>
                </div>
            `;

            this._stageEl = this._shadow.getElementById('stage');
            this._glCanvas = this._shadow.getElementById('core-gl');
            this._hudCanvas = this._shadow.getElementById('hud-2d');
            this._ctx2d = this._hudCanvas.getContext('2d');
        }

        connectedCallback() {
            this._initThreeCore();
            this._bindPointer();
            this._resizeObserver = new ResizeObserver(() => this._resize());
            this._resizeObserver.observe(this);
            this._resize();
            this._schedule();
        }

        disconnectedCallback() {
            if (this._rafId) cancelAnimationFrame(this._rafId);
            this._rafId = 0;
            if (this._resizeObserver) this._resizeObserver.disconnect();
        }

        attributeChangedCallback(name, _oldVal, newVal) {
            if (name === 'state') this.setState(newVal);
            else if (name === 'hue') this.setHue(Number(newVal));
            else if (name === 'energy') this.setEnergy(Number(newVal));
            else if (name === 'light') this.setLight(Number(newVal));
        }

        get state() {
            return this._state;
        }

        get stats() {
            return { count: this._particleCount, fps: this._fps };
        }

        setState(nextState) {
            const raw = String(nextState || 'idle').trim().toLowerCase();
            const resolved = STATES.includes(raw) ? raw : (ALIAS[raw] || 'idle');
            if (resolved === this._state) return;
            this._state = resolved;
            this.dispatchEvent(new CustomEvent('statechange', { detail: { state: resolved } }));
        }

        setHue(hueDeg) {
            if (Number.isFinite(hueDeg)) {
                // Shift default cyan (185-190) slightly towards rich JARVIS electric cyan-blue (194)
                this._hue = (hueDeg >= 180 && hueDeg <= 198) ? 194 : ((hueDeg % 360) + 360) % 360;
            }
        }

        setLight(val) {
            this._light = clamp(val, 0.2, 1.2);
        }

        setEnergy(val) {
            this._energy = clamp(val, 0, 1.5);
        }

        setVoiceLevel(level) {
            this._voice = clamp(level, 0, 1.4);
        }

        setVoice(level) {
            this.setVoiceLevel(level);
        }

        setSpectrum(freqData) {
            if (!freqData || !freqData.length) return;
            const bins = this._spectrum.length;
            const step = Math.max(1, Math.floor((freqData.length * 0.65) / bins));
            for (let i = 0; i < bins; i++) {
                let acc = 0;
                const base = i * step;
                for (let j = 0; j < step; j++) {
                    acc += (freqData[base + j] || 0);
                }
                this._spectrum[i] = clamp((acc / step) / 215, 0, 1);
            }
        }

        pulse() {
            this._pulse = 1.0;
        }

        pause(flag = true) {
            this._paused = Boolean(flag);
            if (!this._paused) this._schedule();
        }

        destroy() {
            this.disconnectedCallback();
            if (this._renderer) {
                this._renderer.dispose();
                this._renderer = null;
            }
        }

        _bindPointer() {
            this.addEventListener('pointermove', (e) => {
                const rect = this.getBoundingClientRect();
                if (!rect.width || !rect.height) return;
                this._pointer.tx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
                this._pointer.ty = -(((e.clientY - rect.top) / rect.height) * 2 - 1);
            });
            this.addEventListener('pointerleave', () => {
                this._pointer.tx = 0;
                this._pointer.ty = 0;
            });
        }

        _initThreeCore() {
            const THREE = window.THREE;
            if (!THREE) {
                this._useWebGL = false;
                return;
            }
            try {
                this._renderer = new THREE.WebGLRenderer({
                    canvas: this._glCanvas,
                    alpha: true,
                    antialias: true,
                    powerPreference: 'high-performance'
                });
                this._renderer.setClearColor(0x000000, 0);

                this._scene = new THREE.Scene();
                this._camera = new THREE.PerspectiveCamera(36, 1, 0.1, 20);
                this._camera.position.set(0, 0, 3.78);

                this._coreGroup = new THREE.Group();
                this._scene.add(this._coreGroup);

                const sharedUniforms = {
                    uTime: { value: 0 },
                    uVoice: { value: 0 },
                    uPulse: { value: 0 },
                    uPrimary: { value: new THREE.Color(0x00dcff) },
                    uDeep: { value: new THREE.Color(0x073ea8) },
                    uBright: { value: new THREE.Color(0xe6fcff) },
                    uThink: { value: 0 },
                    uAlert: { value: 0 }
                };
                this._uniforms = sharedUniforms;

                // 1. Deep Sapphire Containment Sphere + Fresnel Rim & Dual Specular Flares
                const shellGeo = new THREE.SphereGeometry(1.0, 64, 64);
                const shellMat = new THREE.ShaderMaterial({
                    uniforms: sharedUniforms,
                    transparent: true,
                    depthWrite: false,
                    vertexShader: `
                        varying vec3 vNormal;
                        varying vec3 vWorldPos;
                        varying vec2 vUv;
                        void main() {
                            vUv = uv;
                            vNormal = normalize(normalMatrix * normal);
                            vec4 wp = modelViewMatrix * vec4(position, 1.0);
                            vWorldPos = wp.xyz;
                            gl_Position = projectionMatrix * wp;
                        }
                    `,
                    fragmentShader: `
                        uniform float uTime;
                        uniform float uVoice;
                        uniform float uPulse;
                        uniform vec3 uPrimary;
                        uniform vec3 uDeep;
                        uniform vec3 uBright;
                        varying vec3 vNormal;
                        varying vec3 vWorldPos;
                        varying vec2 vUv;

                        void main() {
                            vec3 viewDir = normalize(-vWorldPos);
                            float ndv = clamp(dot(vNormal, viewDir), 0.0, 1.0);
                            float fresnel = pow(1.0 - ndv, 2.85);
                            float rimSharp = pow(1.0 - ndv, 7.5);

                            // Subtle spherical holographic mesh shimmer near rim
                            float latGrid = smoothstep(0.92, 1.0, abs(sin(vUv.y * 90.0 + uTime * 0.4)));
                            float lonGrid = smoothstep(0.92, 1.0, abs(sin(vUv.x * 120.0 - uTime * 0.3)));
                            float mesh = (latGrid + lonGrid) * 0.14 * smoothstep(0.15, 0.95, 1.0 - ndv);

                            // Dual asymmetric rim hotspots (bottom-left ~7:30 and top-right ~2:00)
                            vec3 flareDirA = normalize(vec3(-0.68, -0.56, 0.47));
                            vec3 flareDirB = normalize(vec3(0.64, 0.54, 0.54));
                            float specA = pow(max(dot(vNormal, flareDirA), 0.0), 14.0) * fresnel;
                            float specB = pow(max(dot(vNormal, flareDirB), 0.0), 16.0) * fresnel;

                            float boost = 1.0 + uVoice * 0.45 + uPulse * 0.35;
                            vec3 baseCol = mix(uDeep * 0.52, uDeep * 1.15, fresnel * 0.75);
                            vec3 rimCol = uPrimary * (fresnel * 1.65 + mesh) * boost
                                        + uBright * (rimSharp * 1.55 + (specA + specB) * 2.15) * boost;

                            vec3 finalCol = baseCol + rimCol;
                            float alpha = clamp(0.70 + fresnel * 0.30, 0.0, 0.99);
                            gl_FragColor = vec4(finalCol, alpha);
                        }
                    `
                });
                this._shellMesh = new THREE.Mesh(shellGeo, shellMat);
                this._coreGroup.add(this._shellMesh);

                // 2. Swirling 3D S-Curve Holographic Plasma Ribbons inside the sphere
                this._ribbons = [];
                for (let rIdx = 0; rIdx < 3; rIdx++) {
                    const ribGeo = new THREE.PlaneGeometry(1.92, 0.92, 128, 36);
                    const ribMat = new THREE.ShaderMaterial({
                        uniforms: {
                            ...sharedUniforms,
                            uPhase: { value: rIdx * 2.094 }
                        },
                        transparent: true,
                        depthWrite: false,
                        side: THREE.DoubleSide,
                        blending: THREE.AdditiveBlending,
                        vertexShader: `
                            uniform float uTime;
                            uniform float uVoice;
                            uniform float uPulse;
                            uniform float uThink;
                            uniform float uPhase;
                            varying vec2 vUv;
                            varying float vEdge;
                            varying float vFold;

                            void main() {
                                vUv = uv;
                                float u = (uv.x - 0.5) * 2.0; // -1..1
                                float v = (uv.y - 0.5) * 2.0; // -1..1
                                float t = uTime * (0.55 + uThink * 0.55) + uPhase;

                                // S-curve diagonal wave across the sphere
                                float amp = 0.44 + uVoice * 0.16 + uPulse * 0.10;
                                float sWave = amp * sin(u * 2.35 + sin(t * 0.7) * 0.55);
                                float twist = u * 1.65 + t * 0.65;

                                vec3 p;
                                p.x = u * 0.88;
                                p.y = sWave + v * 0.34 * cos(twist);
                                p.z = v * 0.38 * sin(twist) + 0.24 * cos(u * 2.1 - t * 0.5);

                                // Rotate diagonally (~32 deg) to match the JARVIS S-ribbon
                                float ang = 0.56 + uPhase * 0.18;
                                float ca = cos(ang), sa = sin(ang);
                                vec2 rotXY = vec2(p.x * ca - p.y * sa, p.x * sa + p.y * ca);
                                p.x = rotXY.x;
                                p.y = rotXY.y;

                                // Softly confine inside unit sphere (r <= 0.93)
                                float rad = length(p);
                                if (rad > 0.93) {
                                    p *= 0.93 / rad;
                                }

                                vEdge = 1.0 - abs(v);
                                vFold = 0.5 + 0.5 * sin(u * 7.0 - t * 1.6 + v * 3.5);
                                gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
                            }
                        `,
                        fragmentShader: `
                            uniform float uTime;
                            uniform float uVoice;
                            uniform vec3 uPrimary;
                            uniform vec3 uBright;
                            uniform float uPhase;
                            varying vec2 vUv;
                            varying float vEdge;
                            varying float vFold;

                            void main() {
                                float endFade = smoothstep(0.0, 0.16, vUv.x) * smoothstep(1.0, 0.84, vUv.x);
                                float silk = pow(clamp(vEdge, 0.0, 1.0), 1.45);
                                // Bright glowing ribbon borders + caustic filament lines
                                float borderGlow = pow(1.0 - abs(vEdge - 0.32) * 1.4, 4.0);
                                float filaments = 0.65 + 0.35 * sin(vUv.y * 46.0 + vUv.x * 12.0 - uTime * 1.8 + uPhase);
                                float meshDots = smoothstep(0.86, 1.0, sin(vUv.x * 150.0) * sin(vUv.y * 65.0)) * 0.35;

                                float intensity = endFade * (silk * 0.74 + max(borderGlow, 0.0) * 0.86 + meshDots) * filaments;
                                intensity *= (0.85 + vFold * 0.48 + uVoice * 0.55);

                                vec3 col = mix(uPrimary, uBright, clamp(borderGlow * 0.72 + vFold * 0.28 + uVoice * 0.25, 0.0, 1.0));
                                gl_FragColor = vec4(col * intensity, clamp(intensity * 0.92, 0.0, 0.96));
                            }
                        `
                    });
                    const mesh = new THREE.Mesh(ribGeo, ribMat);
                    this._coreGroup.add(mesh);
                    this._ribbons.push(mesh);
                }

                // 3. 16,000 Luminous Plasma Stream & Stardust Particles inside the sphere
                const count = this._particleCount;
                const positions = new Float32Array(count * 3);
                const seeds = new Float32Array(count * 4);
                for (let i = 0; i < count; i++) {
                    // 70% follow the S-ribbon streams, 30% fill the volumetric sphere
                    const onStream = i < count * 0.7;
                    if (onStream) {
                        const u = (Math.random() * 2 - 1);
                        const v = (Math.random() * 2 - 1);
                        positions[i * 3] = u;
                        positions[i * 3 + 1] = v;
                        positions[i * 3 + 2] = 1.0; // stream flag
                    } else {
                        // Uniform random point in sphere
                        const theta = Math.random() * TAU;
                        const cost = Math.random() * 2 - 1;
                        const sint = Math.sqrt(Math.max(0, 1 - cost * cost));
                        const r = Math.cbrt(Math.random()) * 0.92;
                        positions[i * 3] = r * sint * Math.cos(theta);
                        positions[i * 3 + 1] = r * sint * Math.sin(theta);
                        positions[i * 3 + 2] = -r * cost - 2.0; // volume flag (< -1)
                    }
                    seeds[i * 4] = Math.random();
                    seeds[i * 4 + 1] = Math.random();
                    seeds[i * 4 + 2] = Math.random();
                    seeds[i * 4 + 3] = onStream ? 1.0 : 0.0;
                }

                const pGeo = new THREE.BufferGeometry();
                pGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
                pGeo.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 4));

                const pMat = new THREE.ShaderMaterial({
                    uniforms: {
                        ...sharedUniforms,
                        uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2.5) }
                    },
                    transparent: true,
                    depthWrite: false,
                    blending: THREE.AdditiveBlending,
                    vertexShader: `
                        attribute vec4 aSeed;
                        uniform float uTime;
                        uniform float uVoice;
                        uniform float uPulse;
                        uniform float uThink;
                        uniform float uPixelRatio;
                        varying float vAlpha;
                        varying float vSpark;

                        void main() {
                            float t = uTime * (0.45 + uThink * 0.5);
                            vec3 p;
                            if (aSeed.w > 0.5) {
                                // Flowing along the S-curve plasma streams
                                float u = mod(position.x * 0.5 + 0.5 + t * (0.08 + aSeed.x * 0.06), 1.0) * 2.0 - 1.0;
                                float v = position.y;
                                float phase = floor(aSeed.y * 3.0) * 2.094;
                                float amp = 0.44 + uVoice * 0.17 + uPulse * 0.10;
                                float sWave = amp * sin(u * 2.35 + sin(t * 0.7 + phase) * 0.55);
                                float twist = u * 1.65 + t * 0.65 + phase;

                                p.x = u * 0.90;
                                p.y = sWave + v * 0.34 * cos(twist) + (aSeed.z - 0.5) * 0.08;
                                p.z = v * 0.38 * sin(twist) + 0.22 * cos(u * 2.1 - t * 0.5);

                                float ang = 0.56 + phase * 0.18;
                                float ca = cos(ang), sa = sin(ang);
                                p.xy = vec2(p.x * ca - p.y * sa, p.x * sa + p.y * ca);
                                vAlpha = smoothstep(0.0, 0.15, (u + 1.0) * 0.5) * smoothstep(1.0, 0.85, (u + 1.0) * 0.5) * 0.46;
                            } else {
                                // Volumetric drifting stardust inside sphere
                                vec3 base = vec3(position.x, position.y, position.z + 2.0);
                                float sw = t * 0.22 + aSeed.x * 6.28;
                                float cs = cos(sw * 0.4), sn = sin(sw * 0.4);
                                p = vec3(base.x * cs - base.z * sn, base.y + sin(sw) * 0.04, base.x * sn + base.z * cs);
                                vAlpha = 0.34;
                            }

                            float rad = length(p);
                            if (rad > 0.93) p *= 0.93 / rad;

                            vSpark = 0.5 + 0.5 * sin(uTime * (2.5 + aSeed.x * 4.0) + aSeed.y * 12.0);
                            vec4 mv = modelViewMatrix * vec4(p, 1.0);
                            gl_PointSize = (1.35 + aSeed.z * 2.1 + uVoice * 1.1) * uPixelRatio * (3.6 / max(-mv.z, 1.0));
                            gl_Position = projectionMatrix * mv;
                        }
                    `,
                    fragmentShader: `
                        uniform vec3 uPrimary;
                        uniform vec3 uBright;
                        varying float vAlpha;
                        varying float vSpark;

                        void main() {
                            vec2 d = gl_PointCoord - 0.5;
                            float r2 = dot(d, d);
                            if (r2 > 0.25) discard;
                            float falloff = exp(-r2 * 13.0);
                            vec3 col = mix(uPrimary, uBright, vSpark * 0.65);
                            gl_FragColor = vec4(col, falloff * vAlpha * (0.55 + vSpark * 0.45));
                        }
                    `
                });

                this._particles = new THREE.Points(pGeo, pMat);
                this._coreGroup.add(this._particles);
                this._useWebGL = true;
            } catch (err) {
                console.warn('[JARVIS-ORB] WebGL fallback to 2D core:', err);
                this._useWebGL = false;
            }
        }

        _resize() {
            const rect = this.getBoundingClientRect();
            const w = Math.max(240, Math.floor(rect.width || 500));
            const h = Math.max(240, Math.floor(rect.height || 500));
            const dpr = Math.min(window.devicePixelRatio || 1, 2.5);

            this._width = w;
            this._height = h;
            this._dpr = dpr;

            this._hudCanvas.width = Math.floor(w * dpr);
            this._hudCanvas.height = Math.floor(h * dpr);

            // Center the orb slightly above vertical midpoint so the JARVIS waveform fits cleanly underneath
            const minDim = Math.min(w, h);
            this._cx = w * 0.5;
            this._cy = h * 0.465;
            this._baseR = minDim * 0.445;

            if (this._useWebGL && this._renderer && this._camera) {
                // Position the WebGL canvas concentrically over the core sphere
                const coreRadiusPx = this._baseR * 0.475;
                const coreDiam = Math.ceil(coreRadiusPx * 2.35);
                this._glCanvas.style.width = `${coreDiam}px`;
                this._glCanvas.style.height = `${coreDiam}px`;
                this._glCanvas.style.left = `${Math.round(this._cx - coreDiam * 0.5)}px`;
                this._glCanvas.style.top = `${Math.round(this._cy - coreDiam * 0.5)}px`;
                this._renderer.setPixelRatio(dpr);
                this._renderer.setSize(coreDiam, coreDiam, false);
                this._camera.aspect = 1;
                this._camera.updateProjectionMatrix();
                if (this._particles && this._particles.material.uniforms.uPixelRatio) {
                    this._particles.material.uniforms.uPixelRatio.value = dpr;
                }
            }
        }

        _schedule() {
            if (this._rafId || this._paused) return;
            this._rafId = requestAnimationFrame((now) => this._tick(now));
        }

        _tick(now) {
            this._rafId = 0;
            if (this._paused) return;

            const dt = Math.min(0.05, Math.max(0.001, (now - this._lastTime) / 1000));
            this._lastTime = now;
            const elapsed = (now - this._startTime) / 1000;

            // FPS counter
            this._fpsFrames++;
            if (now - this._fpsLast >= 1000) {
                this._fps = Math.round((this._fpsFrames * 1000) / (now - this._fpsLast));
                this._fpsFrames = 0;
                this._fpsLast = now;
                this.dispatchEvent(new CustomEvent('performance', {
                    detail: { count: this._particleCount, fps: this._fps }
                }));
            }

            // Smooth state weights & audio reactivity
            const targetListen = this._state === 'listening' ? 1 : 0;
            const targetThink = this._state === 'thinking' ? 1 : 0;
            const targetSpeak = this._state === 'speaking' ? 1 : 0;
            const targetAlert = this._state === 'agitated' ? 1 : 0;

            const k = 1 - Math.exp(-dt * 5.5);
            this._modes.listen = lerp(this._modes.listen, targetListen, k);
            this._modes.think = lerp(this._modes.think, targetThink, k);
            this._modes.speak = lerp(this._modes.speak, targetSpeak, k);
            this._modes.alert = lerp(this._modes.alert, targetAlert, k);

            const vk = 1 - Math.exp(-dt * 16);
            this._smoothVoice = lerp(this._smoothVoice, this._voice, vk);
            this._pulse = Math.max(0, this._pulse - dt * 1.65);

            for (let i = 0; i < this._spectrum.length; i++) {
                this._smoothSpectrum[i] = lerp(this._smoothSpectrum[i], this._spectrum[i], vk);
                this._spectrum[i] *= 0.88;
            }

            this._pointer.x = lerp(this._pointer.x, this._pointer.tx, k);
            this._pointer.y = lerp(this._pointer.y, this._pointer.ty, k);

            this._renderWebGLCore(elapsed);
            this._renderHud2D(elapsed);

            this._schedule();
        }

        _renderWebGLCore(t) {
            if (!this._useWebGL || !this._renderer || !this._uniforms) return;

            const activeHue = this._modes.alert > 0.35
                ? lerp(this._hue, 18, this._modes.alert)
                : this._hue;

            const pRgb = hslToRgb(activeHue, 1.0, 0.54);
            const dRgb = hslToRgb(activeHue + 18, 0.92, 0.16);
            const bRgb = hslToRgb(activeHue - 6, 1.0, 0.92);

            this._uniforms.uTime.value = t;
            this._uniforms.uVoice.value = this._smoothVoice;
            this._uniforms.uPulse.value = this._pulse;
            this._uniforms.uThink.value = this._modes.think;
            this._uniforms.uAlert.value = this._modes.alert;
            this._uniforms.uPrimary.value.setRGB(pRgb[0] / 255, pRgb[1] / 255, pRgb[2] / 255);
            this._uniforms.uDeep.value.setRGB(dRgb[0] / 255, dRgb[1] / 255, dRgb[2] / 255);
            this._uniforms.uBright.value.setRGB(bRgb[0] / 255, bRgb[1] / 255, bRgb[2] / 255);

            // Subtle breathing scale + pointer parallax tilt
            const scale = 1.0 + Math.sin(t * 1.4) * 0.012 + this._smoothVoice * 0.038 + this._pulse * 0.05;
            this._coreGroup.scale.setScalar(scale);
            this._coreGroup.rotation.y = this._pointer.x * 0.28 + Math.sin(t * 0.25) * 0.12;
            this._coreGroup.rotation.x = -this._pointer.y * 0.22 + Math.cos(t * 0.2) * 0.08;

            this._renderer.render(this._scene, this._camera);
        }

        _renderHud2D(t) {
            const ctx = this._ctx2d;
            if (!ctx || !this._width) return;

            const dpr = this._dpr;
            const W = this._width;
            const H = this._height;
            const cx = this._cx;
            const cy = this._cy;
            const R = this._baseR;

            ctx.save();
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.clearRect(0, 0, W, H);

            const activeHue = this._modes.alert > 0.35
                ? lerp(this._hue, 18, this._modes.alert)
                : this._hue;

            const colPrimary = hslToRgb(activeHue, 1.0, 0.56);     // Electric cyan
            const colSecondary = hslToRgb(activeHue + 10, 0.9, 0.45); // Sky-cerulean
            const colBright = hslToRgb(activeHue - 5, 1.0, 0.90);  // Ice white-cyan
            const colAmber = [253, 224, 138];                      // Warm JARVIS gold/amber accent
            const colAmberGlow = [245, 158, 11];

            const voice = this._smoothVoice;
            const pulse = this._pulse;
            const speedMul = 1.0 + this._modes.think * 1.85 + voice * 0.45;

            // 0. Fallback 2D plasma core if WebGL is unavailable
            if (!this._useWebGL) {
                this._drawFallback2DCore(ctx, cx, cy, R * 0.44, colPrimary, colBright, t, voice);
            }

            // 1. Ambient Core Rim Bloom (bridges 3D WebGL core and inner rings)
            ctx.save();
            ctx.globalCompositeOperation = 'lighter';
            const coreR = R * 0.445;
            const bloomGrad = ctx.createRadialGradient(cx, cy, coreR * 0.72, cx, cy, R * 0.92);
            bloomGrad.addColorStop(0.0, rgbaStr(colPrimary, 0.0));
            bloomGrad.addColorStop(0.24, rgbaStr(colPrimary, 0.24 + voice * 0.14));
            bloomGrad.addColorStop(0.32, rgbaStr(colBright, 0.16 + voice * 0.12));
            bloomGrad.addColorStop(0.65, rgbaStr(colSecondary, 0.07));
            bloomGrad.addColorStop(1.0, 'rgba(0,0,0,0)');
            ctx.fillStyle = bloomGrad;
            ctx.beginPath();
            ctx.arc(cx, cy, R * 0.92, 0, TAU);
            ctx.fill();
            ctx.restore();

            // 2. Crosshair Hairline Axes & Top Reticle Node
            ctx.save();
            const hGrad = ctx.createLinearGradient(cx - R * 1.18, cy, cx + R * 1.18, cy);
            hGrad.addColorStop(0, 'rgba(0,0,0,0)');
            hGrad.addColorStop(0.18, rgbaStr(colPrimary, 0.32));
            hGrad.addColorStop(0.32, 'rgba(0,0,0,0)');
            hGrad.addColorStop(0.68, 'rgba(0,0,0,0)');
            hGrad.addColorStop(0.82, rgbaStr(colPrimary, 0.32));
            hGrad.addColorStop(1, 'rgba(0,0,0,0)');
            ctx.strokeStyle = hGrad;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(cx - R * 1.18, cy);
            ctx.lineTo(cx + R * 1.18, cy);
            ctx.stroke();

            const vGrad = ctx.createLinearGradient(cx, cy - R * 1.08, cx, cy + R * 0.92);
            vGrad.addColorStop(0, rgbaStr(colPrimary, 0.4));
            vGrad.addColorStop(0.22, rgbaStr(colPrimary, 0.22));
            vGrad.addColorStop(0.34, 'rgba(0,0,0,0)');
            vGrad.addColorStop(0.66, 'rgba(0,0,0,0)');
            vGrad.addColorStop(0.85, rgbaStr(colPrimary, 0.22));
            vGrad.addColorStop(1, 'rgba(0,0,0,0)');
            ctx.strokeStyle = vGrad;
            ctx.beginPath();
            ctx.moveTo(cx, cy - R * 1.08);
            ctx.lineTo(cx, cy + R * 0.90);
            ctx.stroke();

            // Top cardinal reticle node (small hollow circle + center dot at y = cy - R * 0.93)
            const topNodeY = cy - R * 0.93;
            ctx.strokeStyle = rgbaStr(colPrimary, 0.65);
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.arc(cx, topNodeY, 6, 0, TAU);
            ctx.stroke();
            ctx.fillStyle = rgbaStr(colBright, 0.95);
            ctx.beginPath();
            ctx.arc(cx, topNodeY, 2.2, 0, TAU);
            ctx.fill();
            ctx.restore();

            // 3. Curved Dotted Flank Arcs (left & right outer flanks, matching reference image)
            ctx.save();
            const flankRadii = [R * 0.89, R * 0.94, R * 0.99, R * 1.04];
            for (let ri = 0; ri < flankRadii.length; ri++) {
                const fr = flankRadii[ri];
                const steps = 11 - ri;
                const spread = 0.36 - ri * 0.035;
                for (const baseAng of [0, Math.PI]) {
                    for (let s = -steps; s <= steps; s++) {
                        const frac = Math.abs(s) / (steps + 1);
                        const ang = baseAng + (s / steps) * spread;
                        const dx = cx + Math.cos(ang) * fr;
                        const dy = cy + Math.sin(ang) * fr;
                        const alpha = (1 - frac) * (0.52 - ri * 0.09);
                        ctx.fillStyle = rgbaStr(colBright, alpha);
                        ctx.beginPath();
                        ctx.arc(dx, dy, 1.15, 0, TAU);
                        ctx.fill();
                    }
                }
            }
            ctx.restore();

            // 4. Outermost Hairline Perimeter Ring (R * 0.84)
            const rOuterHair = R * 0.845;
            ctx.save();
            ctx.strokeStyle = rgbaStr(colPrimary, 0.36);
            ctx.lineWidth = 1.1;
            ctx.beginPath();
            ctx.arc(cx, cy, rOuterHair, 0, TAU);
            ctx.stroke();
            ctx.restore();

            // 5. Primary Glowing Neon Halo Ring (R * 0.785) + Left/Right Optical Flares
            const rNeon = R * 0.785;
            ctx.save();
            ctx.globalCompositeOperation = 'lighter';
            ctx.shadowColor = rgbaStr(colPrimary, 0.95);
            ctx.shadowBlur = 18 + voice * 12;
            ctx.strokeStyle = rgbaStr(colPrimary, 0.82 + voice * 0.16);
            ctx.lineWidth = 2.4;
            ctx.beginPath();
            ctx.arc(cx, cy, rNeon, 0, TAU);
            ctx.stroke();

            // Bright crisp inner filament on neon ring
            ctx.shadowBlur = 6;
            ctx.strokeStyle = rgbaStr(colBright, 0.65 + voice * 0.25);
            ctx.lineWidth = 1.0;
            ctx.beginPath();
            ctx.arc(cx, cy, rNeon, 0, TAU);
            ctx.stroke();

            // Left & right horizontal axis intersection flares on the neon ring
            for (const fx of [cx - rNeon, cx + rNeon]) {
                const fg = ctx.createRadialGradient(fx, cy, 0, fx, cy, 18 + voice * 8);
                fg.addColorStop(0, rgbaStr(colBright, 0.95));
                fg.addColorStop(0.3, rgbaStr(colPrimary, 0.55));
                fg.addColorStop(1, 'rgba(0,0,0,0)');
                ctx.fillStyle = fg;
                ctx.beginPath();
                ctx.arc(fx, cy, 18 + voice * 8, 0, TAU);
                ctx.fill();
            }
            ctx.restore();

            // 6. Heavy Segmented Telemetry Track with Cyan & Warm Gold/Amber Blocks (R * 0.715, CW)
            const rTelemetry = R * 0.715;
            const rotA = t * 0.09 * speedMul;
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate(rotA);
            ctx.lineCap = 'butt';

            // Subtle guide rail
            ctx.strokeStyle = rgbaStr(colSecondary, 0.20);
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.arc(0, 0, rTelemetry, 0, TAU);
            ctx.stroke();

            for (const seg of OUTER_TELEMETRY_SEGMENTS) {
                ctx.save();
                if (seg.kind === 'amber') {
                    ctx.globalCompositeOperation = 'lighter';
                    ctx.shadowColor = rgbaStr(colAmberGlow, 0.9);
                    ctx.shadowBlur = 14 + this._modes.think * 8;
                    ctx.strokeStyle = rgbaStr(colAmber, 0.92);
                } else if (seg.kind === 'primary') {
                    ctx.shadowColor = rgbaStr(colPrimary, 0.7);
                    ctx.shadowBlur = 10;
                    ctx.strokeStyle = rgbaStr(colPrimary, 0.78 + voice * 0.2);
                } else {
                    ctx.strokeStyle = rgbaStr(colSecondary, 0.46);
                }
                ctx.lineWidth = seg.w * (R / 260);
                ctx.beginPath();
                ctx.arc(0, 0, rTelemetry, seg.start, seg.start + seg.len);
                ctx.stroke();
                ctx.restore();
            }
            ctx.restore();

            // 7. Precision Degree Ruler Ticks & Micro Circular Nodes (R * 0.645, CCW)
            const rTicks = R * 0.645;
            const rotB = -t * 0.065 * speedMul;
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate(rotB);

            const tickCount = 144;
            for (let i = 0; i < tickCount; i++) {
                const ang = (i / tickCount) * TAU;
                const isMajor = i % 12 === 0;
                const isMid = i % 4 === 0;
                const len = (isMajor ? 8.5 : (isMid ? 5.0 : 2.6)) * (R / 260);
                const ca = Math.cos(ang), sa = Math.sin(ang);
                ctx.strokeStyle = isMajor ? rgbaStr(colBright, 0.78) : rgbaStr(colPrimary, isMid ? 0.48 : 0.26);
                ctx.lineWidth = isMajor ? 1.3 : 0.9;
                ctx.beginPath();
                ctx.moveTo(ca * (rTicks - len * 0.5), sa * (rTicks - len * 0.5));
                ctx.lineTo(ca * (rTicks + len * 0.5), sa * (rTicks + len * 0.5));
                ctx.stroke();
            }

            // 3 small hollow circular node markers ('o') on the tick track
            for (const mAng of [0.85, 2.95, 4.85]) {
                const mx = Math.cos(mAng) * (rTicks + 7 * (R / 260));
                const my = Math.sin(mAng) * (rTicks + 7 * (R / 260));
                ctx.strokeStyle = rgbaStr(colBright, 0.85);
                ctx.lineWidth = 1.3;
                ctx.beginPath();
                ctx.arc(mx, my, 3.6 * (R / 260), 0, TAU);
                ctx.stroke();
            }
            ctx.restore();

            // 8. Mid Technical Stepped Arcs & Dashed Ring (R * 0.57, CW)
            const rMid = R * 0.57;
            const rotC = t * 0.14 * speedMul;
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate(rotC);

            ctx.setLineDash([3, 5]);
            ctx.strokeStyle = rgbaStr(colPrimary, 0.34);
            ctx.lineWidth = 1.1;
            ctx.beginPath();
            ctx.arc(0, 0, rMid - 6 * (R / 260), 0, TAU);
            ctx.stroke();
            ctx.setLineDash([]);

            for (const seg of MID_BRACKET_SEGMENTS) {
                ctx.save();
                if (seg.bright) {
                    ctx.globalCompositeOperation = 'lighter';
                    ctx.shadowColor = rgbaStr(colPrimary, 0.8);
                    ctx.shadowBlur = 10;
                    ctx.strokeStyle = rgbaStr(colBright, 0.72 + voice * 0.25);
                } else {
                    ctx.strokeStyle = rgbaStr(colSecondary, 0.45);
                }
                ctx.lineWidth = seg.w * (R / 260);
                ctx.beginPath();
                ctx.arc(0, 0, rMid, seg.start, seg.start + seg.len);
                ctx.stroke();
                ctx.restore();
            }
            ctx.restore();

            // 9. Inner Containment Collar & Crisp Sphere Rim (R * 0.48 & R * 0.445)
            const rCollar = R * 0.488;
            const rotD = -t * 0.18 * speedMul;
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate(rotD);
            for (const seg of INNER_COLLAR_SEGMENTS) {
                ctx.strokeStyle = rgbaStr(colPrimary, 0.58 + voice * 0.25);
                ctx.lineWidth = seg.w * (R / 260);
                ctx.beginPath();
                ctx.arc(0, 0, rCollar, seg.start, seg.start + seg.len);
                ctx.stroke();
            }
            ctx.restore();

            // Bright crisp containment rim around the 3D plasma sphere
            ctx.save();
            ctx.globalCompositeOperation = 'lighter';
            ctx.shadowColor = rgbaStr(colPrimary, 0.95);
            ctx.shadowBlur = 16 + voice * 14 + pulse * 16;
            ctx.strokeStyle = rgbaStr(colBright, 0.82 + voice * 0.18);
            ctx.lineWidth = 2.0;
            ctx.beginPath();
            ctx.arc(cx, cy, coreR, 0, TAU);
            ctx.stroke();

            // Pulse shockwave ring on click/reaction
            if (pulse > 0.01) {
                const pr = lerp(coreR, R * 0.86, 1 - pulse);
                ctx.strokeStyle = rgbaStr(colBright, pulse * 0.75);
                ctx.lineWidth = 2.2 * pulse;
                ctx.beginPath();
                ctx.arc(cx, cy, pr, 0, TAU);
                ctx.stroke();
            }
            ctx.restore();

            // 10. Bottom Symmetrical JARVIS Equalizer Waveform:  ..... (  ..||l|l||..  ) .....
            this._drawJarvisWaveform(ctx, cx, cy + R * 0.985, R, colPrimary, colBright, t, voice);

            ctx.restore();
        }

        _drawJarvisWaveform(ctx, wx, wy, R, colPrimary, colBright, t, voice) {
            if (wy > this._height - 10) wy = this._height - 16;
            const halfSpan = R * 0.36;
            const bracketR = Math.max(14, R * 0.085);

            ctx.save();
            ctx.globalCompositeOperation = 'lighter';

            // Curved left '(' and right ')' brackets
            ctx.shadowColor = rgbaStr(colPrimary, 0.8);
            ctx.shadowBlur = 8;
            ctx.strokeStyle = rgbaStr(colPrimary, 0.82);
            ctx.lineWidth = 1.8;

            // Left '('
            ctx.beginPath();
            ctx.arc(wx - halfSpan + bracketR * 0.75, wy, bracketR, Math.PI * 0.68, Math.PI * 1.32);
            ctx.stroke();

            // Right ')'
            ctx.beginPath();
            ctx.arc(wx + halfSpan - bracketR * 0.75, wy, bracketR, -Math.PI * 0.32, Math.PI * 0.32);
            ctx.stroke();

            // Trailing dots '.....' outside brackets
            for (const dir of [-1, 1]) {
                for (let d = 1; d <= 5; d++) {
                    const dx = wx + dir * (halfSpan + 6 + d * 6.5);
                    ctx.fillStyle = rgbaStr(colPrimary, 0.62 - d * 0.09);
                    ctx.beginPath();
                    ctx.arc(dx, wy, 1.25, 0, TAU);
                    ctx.fill();
                }
            }

            // Center horizontal glow baseline
            const baseGrad = ctx.createLinearGradient(wx - halfSpan * 0.85, wy, wx + halfSpan * 0.85, wy);
            baseGrad.addColorStop(0, 'rgba(0,0,0,0)');
            baseGrad.addColorStop(0.25, rgbaStr(colPrimary, 0.45));
            baseGrad.addColorStop(0.5, rgbaStr(colBright, 0.75));
            baseGrad.addColorStop(0.75, rgbaStr(colPrimary, 0.45));
            baseGrad.addColorStop(1, 'rgba(0,0,0,0)');
            ctx.strokeStyle = baseGrad;
            ctx.lineWidth = 1.1;
            ctx.beginPath();
            ctx.moveTo(wx - halfSpan * 0.85, wy);
            ctx.lineTo(wx + halfSpan * 0.85, wy);
            ctx.stroke();

            // Symmetrical vertical frequency bars
            const numHalf = 14;
            const innerSpan = halfSpan * 0.78;
            const maxBarH = Math.max(12, R * 0.09);
            const active = voice > 0.02 || this._modes.listen > 0.1 || this._modes.speak > 0.1;

            ctx.lineCap = 'round';
            for (let i = -numHalf; i <= numHalf; i++) {
                const absI = Math.abs(i);
                const norm = absI / numHalf; // 0 at center, 1 at edges
                const envelope = Math.cos(norm * Math.PI * 0.5);
                const specVal = this._smoothSpectrum[Math.min(this._smoothSpectrum.length - 1, absI * 2)] || 0;

                // Idle subtle shimmer vs active voice bars
                const idleWave = 0.14 + 0.10 * Math.sin(t * 3.1 - absI * 0.55);
                const voiceWave = (specVal * 0.75 + voice * (0.45 + 0.45 * Math.abs(Math.sin(t * 14 + i * 1.3))));
                const amp = clamp((active ? Math.max(idleWave, voiceWave) : idleWave) * envelope, 0.04, 1.0);

                const bh = Math.max(2.0, amp * maxBarH);
                const bx = wx + (i / numHalf) * innerSpan;

                ctx.strokeStyle = amp > 0.42 ? rgbaStr(colBright, 0.92) : rgbaStr(colPrimary, 0.72 * (1 - norm * 0.45));
                ctx.lineWidth = Math.max(1.5, 2.2 * (R / 260));
                ctx.beginPath();
                ctx.moveTo(bx, wy - bh);
                ctx.lineTo(bx, wy + bh);
                ctx.stroke();
            }

            ctx.restore();
        }

        _drawFallback2DCore(ctx, cx, cy, r, colPrimary, colBright, t, voice) {
            ctx.save();
            const g = ctx.createRadialGradient(cx, cy, r * 0.1, cx, cy, r);
            g.addColorStop(0, 'rgba(3, 24, 68, 0.95)');
            g.addColorStop(0.75, rgbaStr(colPrimary, 0.45));
            g.addColorStop(1, rgbaStr(colBright, 0.9));
            ctx.fillStyle = g;
            ctx.beginPath();
            ctx.arc(cx, cy, r, 0, TAU);
            ctx.fill();

            ctx.globalCompositeOperation = 'lighter';
            ctx.strokeStyle = rgbaStr(colBright, 0.65 + voice * 0.3);
            ctx.lineWidth = 2.2;
            ctx.beginPath();
            for (let k = -24; k <= 24; k++) {
                const u = k / 24;
                const px = cx + u * r * 0.85;
                const py = cy + Math.sin(u * 2.4 + t * 1.5) * r * (0.36 + voice * 0.12);
                if (k === -24) ctx.moveTo(px, py);
                else ctx.lineTo(px, py);
            }
            ctx.stroke();
            ctx.restore();
        }
    }

    if (window.customElements && !window.customElements.get('jarvis-orb')) {
        window.customElements.define('jarvis-orb', JarvisOrb);
    }
    window.JarvisOrb = JarvisOrb;
})();
