/**
 * F.R.E.J.A. - 3D Humanoid Particle Engine
 * 
 * Based on Reznikov Engineering / Apex Humanoid Architecture:
 * 1. 3D Particle Mesh & Point Cloud sampled from holographic artwork.
 * 2. Head turning & 3D depth tracking following cursor/camera with silhouette rim glow.
 * 3. Moods blooming from the face via expanding spherical wavefronts (Idle, Listening, Thinking, Speaking).
 * 4. The Birth assembly particle stream with finale shockwave, Replay & Skip controls.
 * 5. Subtle organic chest breathing simulation.
 * 6. Live Web Audio amplitude analysis driving speaking core and ribbons.
 * 7. Scalable performance (High / Eco / Off) and respects prefers-reduced-motion.
 */

class FrejaHumanoidEngine {
    constructor(containerId) {
        this.container = document.getElementById(containerId);
        if (!this.container) {
            console.warn(`[HUMANOID] Container #${containerId} not found.`);
            return;
        }

        // Configuration
        this.fxMode = localStorage.getItem('freja_humanoid_fx') || 'high'; // 'high' | 'eco' | 'off'
        this.trackingMode = 'mouse'; // 'mouse' | 'camera' | 'off'
        this.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

        // Visual States: 'IDLE' | 'LISTENING' | 'THINKING' | 'SPEAKING'
        this.currentMood = 'IDLE';
        this.previousMood = 'IDLE';
        this.bloomProgress = 1.0; // 0.0 to 1.0
        this.bloomDuration = 1000; // ms
        this.bloomStartTime = 0;

        // Assembly Animation ("The Birth")
        this.isAssembling = false;
        this.assemblyProgress = 1.0; // 1.0 = fully assembled
        this.assemblyDuration = 2800; // ms
        this.assemblyStartTime = 0;

        // Shockwave finale
        this.shockwaveActive = false;
        this.shockwaveRadius = 0;
        this.shockwaveMaxRadius = 600;
        this.shockwaveStartTime = 0;
        this.shockwaveDuration = 2000; // ms

        // Head tracking target & smoothed orientation
        this.targetAngleX = 0;
        this.targetAngleY = 0;
        this.currentAngleX = 0;
        this.currentAngleY = 0;

        // Audio reactivity
        this.audioAmp = 0;
        this.audioData = new Uint8Array(64);

        // Performance diagnostics
        this.fps = 60;
        this.frameCount = 0;
        this.lastFpsUpdate = performance.now();
        this.particleCount = 0;

        // Three.js instances
        this.scene = null;
        this.camera = null;
        this.renderer = null;
        this.particlesGeometry = null;
        this.particlesMaterial = null;
        this.particlesMesh = null;

        // Particle data arrays
        this.posOriginal = null;
        this.posAssemblyOrigin = null;
        this.colorsOriginal = null;
        this.particleDepths = null;
        this.isHeadArray = null;
        this.distFromFace = null;

        this.clock = typeof THREE !== 'undefined' ? new THREE.Clock() : null;
        this.time = 0;
        this.animFrameId = null;

        this.init();
    }

    async init() {
        if (typeof THREE === 'undefined') {
            console.error("[HUMANOID] Three.js not loaded. Humanoid engine cannot initialize.");
            return;
        }

        this.setupScene();
        this.setupEventListeners();
        await this.loadAndSampleArtwork('assets/freja_holo_avatar.png?v=6');
        this.startAssembly();
        this.animate();
    }

    setupScene() {
        const width = this.container.clientWidth || window.innerWidth;
        const height = this.container.clientHeight || window.innerHeight;

        this.scene = new THREE.Scene();
        this.scene.fog = new THREE.FogExp2(0x040810, 0.0008);

        this.camera = new THREE.PerspectiveCamera(45, width / height, 1, 3000);
        this.camera.position.set(0, -30, 800);

        this.renderer = new THREE.WebGLRenderer({
            alpha: true,
            antialias: true,
            powerPreference: "high-performance"
        });
        this.renderer.setSize(width, height);
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.setClearColor(0x000000, 0);
        this.renderer.outputEncoding = THREE.sRGBEncoding;

        // Clean container and attach canvas
        this.container.innerHTML = '';
        this.renderer.domElement.id = 'humanoid-webgl-canvas';
        this.container.appendChild(this.renderer.domElement);

        window.addEventListener('resize', () => this.onWindowResize());
    }

    setContainer(containerId) {
        const newContainer = document.getElementById(containerId);
        if (!newContainer || !this.renderer) return;
        this.container = newContainer;
        newContainer.innerHTML = '';
        newContainer.appendChild(this.renderer.domElement);
        this.onWindowResize();
    }

    // Visualizer compatibility interface
    get state() {
        const revMap = { 'IDLE': 'SLEEPING', 'LISTENING': 'LISTENING', 'THINKING': 'PROCESSING', 'SPEAKING': 'SPEAKING' };
        return revMap[this.currentMood] || 'SLEEPING';
    }

    set state(val) {
        const moodMap = { 'SLEEPING': 'IDLE', 'LISTENING': 'LISTENING', 'PROCESSING': 'THINKING', 'SPEAKING': 'SPEAKING' };
        this.setMood(moodMap[val] || 'IDLE');
    }

    setThemeHue(hue) {
        this.themeHue = hue;
    }

    startAnimation() {
        // Continuous render loop active
    }

    onWindowResize() {
        if (!this.container || !this.renderer || !this.camera) return;
        const width = this.container.clientWidth || window.innerWidth;
        const height = this.container.clientHeight || window.innerHeight;
        this.camera.aspect = width / height;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(width, height);
    }

    setupEventListeners() {
        // Track mouse position across screen
        window.addEventListener('mousemove', (e) => {
            if (this.trackingMode !== 'mouse' || this.reducedMotion) return;
            const normX = (e.clientX / window.innerWidth) * 2 - 1;
            const normY = -(e.clientY / window.innerHeight) * 2 + 1;

            // Maximum realistic turn angles (in radians: ~0.45 rad = ~25 deg)
            this.targetAngleY = normX * 0.42;
            this.targetAngleX = -normY * 0.28;
        });

        // Reset to neutral baseline when mouse leaves
        document.addEventListener('mouseleave', () => {
            this.targetAngleX = 0;
            this.targetAngleY = 0;
        });
    }

    async loadAndSampleArtwork(imageSrc) {
        return new Promise((resolve) => {
            const img = new Image();
            img.crossOrigin = 'Anonymous';
            img.onload = () => {
                this.sampleImageToParticles(img);
                resolve();
            };
            img.onerror = () => {
                console.error("[HUMANOID] Failed to load avatar image:", imageSrc);
                resolve();
            };
            img.src = imageSrc;
        });
    }

    sampleImageToParticles(img) {
        const sampleCanvas = document.createElement('canvas');
        const sCtx = sampleCanvas.getContext('2d');
        
        // Sampling resolution based on fxMode
        const targetWidth = this.fxMode === 'eco' ? 220 : 280;
        const scale = targetWidth / img.width;
        const targetHeight = Math.floor(img.height * scale);

        sampleCanvas.width = targetWidth;
        sampleCanvas.height = targetHeight;
        sCtx.drawImage(img, 0, 0, targetWidth, targetHeight);

        const imgData = sCtx.getImageData(0, 0, targetWidth, targetHeight);
        const data = imgData.data;

        const positions = [];
        const assemblyOrigins = [];
        const colors = [];
        const depths = [];
        const isHeadFlags = [];
        const distFromFaces = [];

        const worldWidth = 360;
        const worldHeight = (targetHeight / targetWidth) * worldWidth;
        const halfW = worldWidth / 2;
        const halfH = worldHeight / 2;

        // Head region geometry parameters
        const headCenterNormX = 0.495;
        const headCenterNormY = 0.28; // Upper torso/head
        const headRadiusNorm = 0.26;
        const headCenterWorldX = (headCenterNormX - 0.5) * worldWidth;
        const headCenterWorldY = -(headCenterNormY - 0.5) * worldHeight;
        const headRadiusWorld = headRadiusNorm * worldWidth;

        // Step through sampled pixels
        const step = this.fxMode === 'eco' ? 2 : 1;
        for (let py = 0; py < targetHeight; py += step) {
            for (let px = 0; px < targetWidth; px += step) {
                const idx = (py * targetWidth + px) * 4;
                const rNorm = data[idx] / 255;
                const gNorm = data[idx + 1] / 255;
                const bNorm = data[idx + 2] / 255;
                const a = data[idx + 3] / 255;

                // Luminous gamma & brightness boost (lifts dark & mid tones dramatically)
                let r = Math.min(1.0, Math.pow(rNorm, 0.55) * 1.55);
                let g = Math.min(1.0, Math.pow(gNorm, 0.55) * 1.55);
                let b = Math.min(1.0, Math.pow(bNorm, 0.55) * 1.55);

                // Add a bright, luminous floor so the humanoid is clear, vivid, and light
                const maxVal = Math.max(r, g, b);
                if (maxVal > 0.03) {
                    r = Math.min(1.0, r + 0.12);
                    g = Math.min(1.0, g + 0.18);
                    b = Math.min(1.0, b + 0.24);
                }

                // Only keep non-transparent avatar pixels
                if (a > 0.08 && (r > 0.03 || g > 0.03 || b > 0.03)) {
                    // World coordinates
                    const wx = (px / targetWidth) * worldWidth - halfW;
                    const wy = -((py / targetHeight) * worldHeight - halfH);

                    // Spherical cranial depth calculation
                    const dxHead = (wx - headCenterWorldX) / headRadiusWorld;
                    const dyHead = (wy - headCenterWorldY) / headRadiusWorld;
                    const rHeadSq = dxHead * dxHead + dyHead * dyHead;

                    let wz = 0;
                    let isHead = 0;
                    if (rHeadSq < 1.0) {
                        // Dome depth curve
                        wz = Math.sqrt(1.0 - rHeadSq) * 110.0;
                        isHead = 1;
                    } else if (wy > -100) {
                        // Upper torso mild curvature
                        wz = Math.max(0, 1.0 - Math.abs(wx / halfW)) * 25.0;
                    }

                    positions.push(wx, wy, wz);

                    // Assembly stream origin (raining in an arcing celestial river from top-left/top-center)
                    const angle = Math.random() * Math.PI * 2;
                    const emitterDist = 700 + Math.random() * 500;
                    const ox = -200 + Math.cos(angle) * emitterDist * 0.4;
                    const oy = 600 + Math.sin(angle) * emitterDist * 0.6;
                    const oz = (Math.random() - 0.5) * 600;
                    assemblyOrigins.push(ox, oy, oz);

                    colors.push(r, g, b);
                    depths.push(wz);
                    isHeadFlags.push(isHead);

                    // Distance from voice core/face center for blooming wave
                    const distCore = Math.sqrt(
                        Math.pow(wx - headCenterWorldX, 2) + 
                        Math.pow(wy - headCenterWorldY, 2)
                    );
                    distFromFaces.push(distCore);
                }
            }
        }

        this.particleCount = positions.length / 3;
        console.log(`[HUMANOID] Sampled ${this.particleCount} particles from holographic avatar.`);

        // Build Three.js BufferGeometry
        this.posOriginal = new Float32Array(positions);
        this.posAssemblyOrigin = new Float32Array(assemblyOrigins);
        this.colorsOriginal = new Float32Array(colors);
        this.particleDepths = new Float32Array(depths);
        this.isHeadArray = new Float32Array(isHeadFlags);
        this.distFromFace = new Float32Array(distFromFaces);

        this.particlesGeometry = new THREE.BufferGeometry();
        this.particlesGeometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(positions), 3));
        this.particlesGeometry.setAttribute('color', new THREE.BufferAttribute(new Float32Array(colors), 3));

        // Create pure white glowing circular particle texture (preserves true vertex colors)
        const particleTexture = this.createParticleTexture();

        this.particlesMaterial = new THREE.PointsMaterial({
            size: this.fxMode === 'eco' ? 7.2 : 5.2,
            map: particleTexture,
            transparent: true,
            opacity: 1.0,
            vertexColors: true,
            blending: THREE.AdditiveBlending,
            depthWrite: false
        });

        this.particlesMesh = new THREE.Points(this.particlesGeometry, this.particlesMaterial);
        this.scene.add(this.particlesMesh);

        // Rising neural particles streaming up towards clock
        this.initRisingParticles();

        // Bright ambient and point lights for a luminous humanoid
        const cyanLight = new THREE.PointLight(0x00e5ff, 2.2, 1400);
        cyanLight.position.set(0, 100, 300);
        this.scene.add(cyanLight);

        const amberLight = new THREE.PointLight(0xffb020, 1.8, 1100);
        amberLight.position.set(0, -50, 200);
        this.scene.add(amberLight);

        const fillLight = new THREE.AmbientLight(0x255075, 1.5);
        this.scene.add(fillLight);
    }

    initRisingParticles() {
        const count = 120;
        const positions = [];
        const colors = [];
        this.risingParticleData = [];

        for (let i = 0; i < count; i++) {
            const x = (Math.random() - 0.5) * 120;
            const y = -50 + Math.random() * 420;
            const z = (Math.random() - 0.5) * 80;
            positions.push(x, y, z);

            const isOrange = Math.random() < 0.25;
            if (isOrange) {
                colors.push(1.0, 0.65, 0.15);
            } else {
                colors.push(0.0, 0.9, 1.0);
            }

            this.risingParticleData.push({
                x, y, z,
                baseX: x,
                speedY: 1.2 + Math.random() * 2.0,
                swaySpeed: 1.5 + Math.random() * 2.0,
                swayAmp: 10 + Math.random() * 20,
                phase: Math.random() * Math.PI * 2,
                isOrange
            });
        }

        const geo = new THREE.BufferGeometry();
        geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(positions), 3));
        geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(colors), 3));

        const mat = new THREE.PointsMaterial({
            size: 4.8,
            map: this.createParticleTexture(),
            transparent: true,
            opacity: 0.85,
            vertexColors: true,
            blending: THREE.AdditiveBlending,
            depthWrite: false
        });

        this.risingParticlesMesh = new THREE.Points(geo, mat);
        this.scene.add(this.risingParticlesMesh);
    }

    updateRisingParticles() {
        if (!this.risingParticlesMesh || !this.risingParticleData) return;
        const pos = this.risingParticlesMesh.geometry.attributes.position.array;
        const isSpeaking = this.currentMood === 'SPEAKING';

        for (let i = 0; i < this.risingParticleData.length; i++) {
            const p = this.risingParticleData[i];
            p.y += p.speedY * (isSpeaking ? 1.4 : 1.0);
            p.x = p.baseX + Math.sin(this.time * p.swaySpeed + p.phase) * p.swayAmp;

            // Recycle when reaching near top (towards clock)
            if (p.y > 380) {
                p.y = -60 + (Math.random() - 0.5) * 40;
                p.baseX = (Math.random() - 0.5) * 110;
            }

            const i3 = i * 3;
            pos[i3] = p.x;
            pos[i3 + 1] = p.y;
            pos[i3 + 2] = p.z;
        }
        this.risingParticlesMesh.geometry.attributes.position.needsUpdate = true;
    }

    createParticleTexture() {
        const canvas = document.createElement('canvas');
        canvas.width = 64;
        canvas.height = 64;
        const ctx = canvas.getContext('2d');

        const grad = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
        grad.addColorStop(0, 'rgba(255, 255, 255, 1)');
        grad.addColorStop(0.35, 'rgba(255, 255, 255, 0.98)');
        grad.addColorStop(0.7, 'rgba(255, 255, 255, 0.55)');
        grad.addColorStop(1, 'rgba(255, 255, 255, 0)');

        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, 64, 64);

        const texture = new THREE.CanvasTexture(canvas);
        texture.needsUpdate = true;
        return texture;
    }

    startAssembly() {
        if (this.reducedMotion || this.fxMode === 'off') {
            this.isAssembling = false;
            this.assemblyProgress = 1.0;
            return;
        }
        this.isAssembling = true;
        this.assemblyProgress = 0.0;
        this.assemblyStartTime = performance.now();
        this.shockwaveActive = false;
    }

    skipAssembly() {
        this.isAssembling = false;
        this.assemblyProgress = 1.0;
        this.shockwaveActive = false;
        this.resetParticlesToResting();
    }

    replayAssembly() {
        this.startAssembly();
    }

    triggerShockwave() {
        this.shockwaveActive = true;
        this.shockwaveRadius = 0;
        this.shockwaveStartTime = performance.now();
    }

    setMood(mood) {
        if (this.currentMood === mood) return;
        this.previousMood = this.currentMood;
        this.currentMood = mood;
        this.bloomProgress = 0.0;
        this.bloomStartTime = performance.now();
        console.log(`[HUMANOID] Mood blooming: ${this.previousMood} -> ${this.currentMood}`);
    }

    setFxMode(mode) {
        this.fxMode = mode;
        localStorage.setItem('freja_humanoid_fx', mode);
        if (mode === 'off') {
            this.skipAssembly();
            if (this.particlesMaterial) this.particlesMaterial.size = 2.0;
        } else if (mode === 'eco') {
            if (this.particlesMaterial) this.particlesMaterial.size = 3.6;
        } else {
            if (this.particlesMaterial) this.particlesMaterial.size = 2.6;
        }
    }

    setTrackingMode(mode) {
        this.trackingMode = mode;
        if (mode === 'off') {
            this.targetAngleX = 0;
            this.targetAngleY = 0;
        }
    }

    resetParticlesToResting() {
        if (!this.particlesGeometry || !this.posOriginal) return;
        const posAttr = this.particlesGeometry.attributes.position;
        const colAttr = this.particlesGeometry.attributes.color;

        for (let i = 0; i < this.posOriginal.length; i++) {
            posAttr.array[i] = this.posOriginal[i];
        }
        for (let i = 0; i < this.colorsOriginal.length; i++) {
            colAttr.array[i] = this.colorsOriginal[i];
        }
        posAttr.needsUpdate = true;
        colAttr.needsUpdate = true;
    }

    updateAudioAmp() {
        // Read actual Web Audio frequency data if available
        if (typeof soundSynth !== 'undefined' && soundSynth.analyser && soundSynth.initialized) {
            soundSynth.analyser.getByteFrequencyData(this.audioData);
            let sum = 0;
            const count = Math.min(32, this.audioData.length);
            for (let i = 0; i < count; i++) {
                sum += this.audioData[i];
            }
            const rawAmp = (sum / count) / 255.0;
            this.audioAmp += (rawAmp - this.audioAmp) * 0.25;
        } else if (this.currentMood === 'SPEAKING') {
            // Organic simulated cadence during speech if analyser inactive
            const sim = 0.35 + 0.3 * Math.sin(this.time * 5.0) + 0.15 * Math.sin(this.time * 11.0);
            this.audioAmp += (Math.max(0.08, sim) - this.audioAmp) * 0.2;
        } else {
            this.audioAmp += (0.02 - this.audioAmp) * 0.1;
        }
    }

    updateHeadOrientation() {
        // Smooth spring damping (lerp) toward target angles
        const lerpFactor = 0.08;
        this.currentAngleX += (this.targetAngleX - this.currentAngleX) * lerpFactor;
        this.currentAngleY += (this.targetAngleY - this.currentAngleY) * lerpFactor;
    }

    animate() {
        this.animFrameId = requestAnimationFrame(() => this.animate());
        this.time = this.clock ? this.clock.getElapsedTime() : performance.now() * 0.001;
        
        // Measure FPS
        this.frameCount++;
        const now = performance.now();
        if (now - this.lastFpsUpdate >= 1000) {
            this.fps = Math.round((this.frameCount * 1000) / (now - this.lastFpsUpdate));
            this.frameCount = 0;
            this.lastFpsUpdate = now;
            this.updateDiagnosticsUI();
        }

        this.updateAudioAmp();
        this.updateHeadOrientation();
        this.updateParticles(now);
        this.updateRisingParticles();

        if (this.renderer && this.scene && this.camera) {
            this.renderer.render(this.scene, this.camera);
        }
    }

    updateParticles(now) {
        if (!this.particlesGeometry || !this.posOriginal) return;

        const pos = this.particlesGeometry.attributes.position.array;
        const col = this.particlesGeometry.attributes.color.array;
        const count = this.particleCount;

        // 1. Assembly Timeline ("The Birth")
        if (this.isAssembling) {
            const elapsed = now - this.assemblyStartTime;
            this.assemblyProgress = Math.min(1.0, elapsed / this.assemblyDuration);
            if (this.assemblyProgress >= 1.0) {
                this.isAssembling = false;
                this.triggerShockwave();
            }
        }

        // 2. Shockwave Timeline
        let shockwaveR = -1;
        if (this.shockwaveActive) {
            const sElapsed = now - this.shockwaveStartTime;
            const sProg = Math.min(1.0, sElapsed / this.shockwaveDuration);
            shockwaveR = sProg * this.shockwaveMaxRadius;
            if (sProg >= 1.0) {
                this.shockwaveActive = false;
            }
        }

        // 3. Face Bloom Timeline
        if (this.bloomProgress < 1.0) {
            const bElapsed = now - this.bloomStartTime;
            this.bloomProgress = Math.min(1.0, bElapsed / this.bloomDuration);
        }
        const bloomRadius = this.bloomProgress * 420.0;

        // 4. Chest Breathing (subtle harmonic sinus anchored low)
        const breathPhase = Math.sin(this.time * 1.3);
        const breathExpansion = this.reducedMotion || this.fxMode === 'off' ? 0 : breathPhase * 3.5;

        // Trigonometry for head turn around vertical neck axis
        const cosY = Math.cos(this.currentAngleY);
        const sinY = Math.sin(this.currentAngleY);
        const cosX = Math.cos(this.currentAngleX);
        const sinX = Math.sin(this.currentAngleX);

        for (let i = 0; i < count; i++) {
            const i3 = i * 3;
            const ox = this.posOriginal[i3];
            const oy = this.posOriginal[i3 + 1];
            const oz = this.posOriginal[i3 + 2];
            const isHead = this.isHeadArray[i] > 0.5;
            const distFace = this.distFromFace[i];

            let px = ox;
            let py = oy;
            let pz = oz;

            let streamGlow = 0;
            // Apply Assembly Stream
            if (this.isAssembling) {
                // Progressive assembly from left to right / bottom to top
                const particleThreshold = (ox + 350) / 700 * 0.35 + (oy + 300) / 600 * 0.65;
                const localProgress = Math.max(0, Math.min(1, (this.assemblyProgress - particleThreshold * 0.6) / 0.4));
                const ease = localProgress * localProgress * (3 - 2 * localProgress); // Smooth cubic ease

                const ax = this.posAssemblyOrigin[i3];
                const ay = this.posAssemblyOrigin[i3 + 1];
                const az = this.posAssemblyOrigin[i3 + 2];

                // Celestial arcing trajectory
                const arcY = Math.sin(ease * Math.PI) * 120.0;
                px = ax + (ox - ax) * ease;
                py = ay + (oy - ay) * ease + arcY;
                pz = az + (oz - az) * ease;

                if (localProgress > 0 && localProgress < 1) {
                    streamGlow = Math.sin(localProgress * Math.PI) * 0.75;
                }
            } else {
                // Apply Chest Breathing (anchored low, head barely moves)
                if (!isHead && oy < 80) {
                    const breathTorsoFactor = Math.max(0, 1.0 - Math.abs(oy + 80) / 180.0);
                    pz += breathExpansion * breathTorsoFactor;
                    px += (ox > 0 ? 1 : -1) * (breathExpansion * 0.25 * breathTorsoFactor);
                }

                // Apply Head Turning & 3D Depth
                if (isHead) {
                    // Rotate cranial particles around neck center (0, 60, 0)
                    const relX = px;
                    const relY = py - 60;
                    const relZ = pz;

                    // Rotation around Y (horizontal head turn)
                    const rx = relX * cosY - relZ * sinY;
                    const rz = relX * sinY + relZ * cosY;

                    // Rotation around X (mild vertical pitch)
                    const ry = relY * cosX - rz * sinX;
                    const finalZ = relY * sinX + rz * cosX;

                    px = rx;
                    py = ry + 60;
                    pz = finalZ;
                }
            }

            // Shockwave perturbation
            if (this.shockwaveActive && shockwaveR > 0) {
                const waveDiff = Math.abs(distFace - shockwaveR);
                if (waveDiff < 45.0) {
                    const waveIntensity = (1.0 - waveDiff / 45.0) * 18.0;
                    pz += waveIntensity;
                }
            }

            pos[i3] = px;
            pos[i3 + 1] = py;
            pos[i3 + 2] = pz;

            // 5. COLOR & MOOD BLOOMING LOGIC
            let baseR = this.colorsOriginal[i3];
            let baseG = this.colorsOriginal[i3 + 1];
            let baseB = this.colorsOriginal[i3 + 2];

            // Target mood tint
            let targetR = baseR;
            let targetG = baseG;
            let targetB = baseB;

            if (this.currentMood === 'SPEAKING') {
                // Warm amber & radiant voice fire
                const speakFactor = this.audioAmp * 2.2;
                if (distFace < 120) {
                    targetR = Math.min(1.0, baseR * 1.5 + speakFactor * 0.4);
                    targetG = Math.min(1.0, baseG * 1.1 + speakFactor * 0.2);
                    targetB = baseB * 0.7; // Warm shift
                } else {
                    targetR = Math.min(1.0, baseR * 1.2);
                    targetG = Math.min(1.0, baseG * 1.05);
                }
            } else if (this.currentMood === 'LISTENING') {
                // Electric bright cyan pulse
                const pulse = 0.2 + 0.15 * Math.sin(this.time * 4.0);
                targetR = baseR * 0.8;
                targetG = Math.min(1.0, baseG * (1.1 + pulse));
                targetB = Math.min(1.0, baseB * (1.3 + pulse));
            } else if (this.currentMood === 'THINKING') {
                // Deep cognitive violet / indigo flux
                const swirl = 0.25 * Math.sin(this.time * 3.0 + distFace * 0.02);
                targetR = Math.min(1.0, baseR * 1.2 + swirl);
                targetG = baseG * 0.8;
                targetB = Math.min(1.0, baseB * 1.3);
            }

            // Bloom Wavefront Interpolation
            let finalR = targetR;
            let finalG = targetG;
            let finalB = targetB;

            if (this.bloomProgress < 1.0) {
                const rimDist = Math.abs(distFace - bloomRadius);
                if (distFace > bloomRadius) {
                    // Outside bloom wave: still displays previous mood
                    finalR = baseR;
                    finalG = baseG;
                    finalB = baseB;
                } else if (rimDist < 35.0) {
                    // Soft glowing chromatic mix at the rim of the blooming wavefront
                    const rimGlow = (1.0 - rimDist / 35.0) * 0.5;
                    finalR = Math.min(1.0, targetR + rimGlow * 0.4);
                    finalG = Math.min(1.0, targetG + rimGlow * 0.8);
                    finalB = Math.min(1.0, targetB + rimGlow);
                }
            }

            // Silhouette Profile Lighting on Head Turn
            if (isHead && Math.abs(this.currentAngleY) > 0.05) {
                // Normal angle estimation
                const normalZ = pz / 110.0;
                if (normalZ < 0.3) {
                    // Gentle shadow, keeps colors luminous and bright
                    const shadow = Math.max(0.65, normalZ / 0.3);
                    finalR *= shadow;
                    finalG *= shadow;
                    finalB *= shadow;
                } else if (normalZ < 0.65) {
                    // Brighten silhouette rim into luminous cyan/gold profile line
                    const rim = (1.0 - normalZ / 0.65) * 0.6;
                    finalR = Math.min(1.0, finalR + rim * 0.8);
                    finalG = Math.min(1.0, finalG + rim * 0.9);
                    finalB = Math.min(1.0, finalB + rim * 1.0);
                }
            }

            // Shockwave flash illumination
            if (this.shockwaveActive && shockwaveR > 0) {
                const waveDiff = Math.abs(distFace - shockwaveR);
                if (waveDiff < 30.0) {
                    const waveFlash = (1.0 - waveDiff / 30.0) * 0.6;
                    finalR = Math.min(1.0, finalR + waveFlash);
                    finalG = Math.min(1.0, finalG + waveFlash * 1.2);
                    finalB = Math.min(1.0, finalB + waveFlash * 1.4);
                }
            }

            if (streamGlow > 0) {
                finalR = Math.min(1.0, finalR + streamGlow * 0.4);
                finalG = Math.min(1.0, finalG + streamGlow * 0.8);
                finalB = Math.min(1.0, finalB + streamGlow * 1.0);
            }

            col[i3] = finalR;
            col[i3 + 1] = finalG;
            col[i3 + 2] = finalB;
        }

        this.particlesGeometry.attributes.position.needsUpdate = true;
        this.particlesGeometry.attributes.color.needsUpdate = true;
    }

    updateDiagnosticsUI() {
        const elFps = document.getElementById('humanoid-stat-fps');
        const elParticles = document.getElementById('humanoid-stat-particles');
        const elAmp = document.getElementById('humanoid-stat-amp');
        const elAngles = document.getElementById('humanoid-stat-angles');

        if (elFps) elFps.textContent = `${this.fps} FPS`;
        if (elParticles) elParticles.textContent = `${this.particleCount.toLocaleString()} pts`;
        if (elAmp) elAmp.textContent = `${Math.round(this.audioAmp * 100)}%`;
        if (elAngles) {
            const degX = Math.round((this.currentAngleX * 180) / Math.PI);
            const degY = Math.round((this.currentAngleY * 180) / Math.PI);
            elAngles.textContent = `X: ${degX}°, Y: ${degY}°`;
        }
    }

    destroy() {
        if (this.animFrameId) {
            cancelAnimationFrame(this.animFrameId);
            this.animFrameId = null;
        }
        if (this.renderer && this.renderer.domElement && this.renderer.domElement.parentNode) {
            this.renderer.domElement.parentNode.removeChild(this.renderer.domElement);
        }
    }
}

// Global Export
if (typeof window !== 'undefined') {
    window.FrejaHumanoidEngine = FrejaHumanoidEngine;
}
