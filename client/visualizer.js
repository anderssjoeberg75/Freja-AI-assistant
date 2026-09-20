/**
 * F.R.E.J.A. - Holographic Neural Avatar Visualizer
 * 
 * Renders the transparent holographic avatar with floating neural particles that
 * stream all the way up to the system clock, and a soft, organic pulsating
 * orange/amber voice core reacting dynamically to speech.
 */

class ArcReactorVisualizer {
    constructor(canvasId) {
        this.canvas = document.getElementById(canvasId);
        if (!this.canvas) {
            console.warn(`[VISUALIZER] Canvas element '${canvasId}' not found.`);
            return;
        }
        this.ctx = this.canvas.getContext('2d');
        
        // Visualizer States: 'SLEEPING', 'LISTENING', 'PROCESSING', 'SPEAKING'
        this._state = 'SLEEPING';
        this.glowHue = 192; // Holographic Cyan
        this.time = 0;
        
        // Audio analysis and speech pulse state
        this.audioData = new Uint8Array(64);
        this.speechEnergy = 0;
        this.targetSpeechEnergy = 0;
        this.pulse = 0;

        // Parallax head turn tracking
        this.headTurnX = 0;
        this.headTurnY = 0;
        this.targetTurnX = 0;
        this.targetTurnY = 0;
        
        // Load transparent holographic avatar
        this.img = new Image();
        this.imgLoaded = false;
        this.img.onload = () => {
            this.imgLoaded = true;
        };
        this.img.src = 'assets/freja_holo_avatar.png?v=5';

        // Floating ambient particles system (streaming up to the clock)
        this.particles = [];
        this.maxParticles = 180;
        this.initParticles();
        
        this.bindEvents();
    }

    get state() {
        return this._state;
    }

    set state(val) {
        this._state = val;
        if (typeof window !== 'undefined' && window.humanoidEngine) {
            const moodMap = {
                'SLEEPING': 'IDLE',
                'LISTENING': 'LISTENING',
                'PROCESSING': 'THINKING',
                'SPEAKING': 'SPEAKING'
            };
            window.humanoidEngine.setMood(moodMap[val] || 'IDLE');
        }
    }

    setThemeHue(hue) {
        this.glowHue = hue;
    }

    bindEvents() {
        const target = (this.canvas && this.canvas.parentElement) ? this.canvas.parentElement : this.canvas;
        if (target) {
            target.addEventListener('click', () => {
                if (typeof soundSynth !== 'undefined' && soundSynth.playClick) {
                    soundSynth.playClick();
                }
                const btnHumanoid = document.getElementById('btn-humanoid-mode');
                if (btnHumanoid) {
                    btnHumanoid.click();
                } else {
                    this.triggerReaction();
                }
            });
        }

        window.addEventListener('mousemove', (e) => {
            if (!this.canvas) return;
            const rect = this.canvas.getBoundingClientRect();
            const cx = rect.left + rect.width / 2;
            const cy = rect.top + rect.height * 0.45;
            this.targetTurnX = Math.max(-1, Math.min(1, (e.clientX - cx) / 450));
            this.targetTurnY = Math.max(-1, Math.min(1, (e.clientY - cy) / 450));
        });

        document.addEventListener('mouseleave', () => {
            this.targetTurnX = 0;
            this.targetTurnY = 0;
        });
    }

    triggerReaction() {
        if (this.state === 'SLEEPING') {
            this.state = 'PROCESSING';
            setTimeout(() => {
                if (this.state === 'PROCESSING') {
                    this.state = 'SLEEPING';
                }
            }, 1200);
        }
    }

    initParticles() {
        for (let i = 0; i < this.maxParticles; i++) {
            this.particles.push(this.createParticle(true));
        }
    }

    createParticle(randomY = false) {
        const isSpeaking = this.state === 'SPEAKING';
        const w = this.canvas ? this.canvas.width : 480;
        const h = this.canvas ? this.canvas.height : 820;
        
        // Avatar coordinate offsets (avatar sits in lower portion of the tall canvas)
        const avatarSize = w;
        const avatarY = h - 520 + 60; // 360
        const cx = w * 0.495;
        const cyCore = avatarY + avatarSize * 0.425; // ~564
        const headTopY = avatarY + avatarSize * 0.12; // ~418

        const rand = Math.random();
        let isOrange = false;
        let x, y, vy, vx;
        let maxLife;

        if (rand < 0.65) {
            // Rising particles streaming all the way up to the clock
            x = cx + (Math.random() - 0.5) * (avatarSize * 0.3);
            if (randomY) {
                // Distribute evenly all the way from head to top of canvas (near clock)
                y = 15 + Math.random() * (headTopY - 15);
            } else {
                // Spawn on top of cranium
                y = headTopY + (Math.random() - 0.4) * 35;
            }
            vy = -1.2 - Math.random() * 1.8; // Strong, smooth upward ascent
            vx = (Math.random() - 0.5) * 0.6;
            isOrange = Math.random() < (isSpeaking ? 0.35 : 0.18);
            maxLife = 200 + Math.random() * 160;
        } else if (rand < 0.85) {
            // Voice core sparks from mouth
            x = cx + (Math.random() - 0.5) * (avatarSize * 0.22);
            y = randomY ? (cyCore - Math.random() * 220) : (cyCore + (Math.random() - 0.5) * 40);
            vy = -0.9 - Math.random() * 1.4;
            vx = (Math.random() - 0.5) * 0.6;
            isOrange = true;
            maxLife = 220 + Math.random() * 140;
        } else {
            // Ambient ether particles along shoulders
            x = cx + (Math.random() - 0.5) * (avatarSize * 0.8);
            y = randomY ? (avatarY + Math.random() * 300) : (avatarY + avatarSize * 0.6 + Math.random() * (avatarSize * 0.35));
            vy = -0.4 - Math.random() * 0.9;
            vx = (Math.random() - 0.5) * 0.6;
            isOrange = Math.random() < 0.2;
            maxLife = 180 + Math.random() * 120;
        }

        return {
            x,
            y,
            vx,
            vy,
            size: Math.random() * 2.2 + 0.8,
            alpha: Math.random() * 0.7 + 0.3,
            maxLife,
            life: randomY ? Math.random() * maxLife : 0,
            isOrange
        };
    }

    startAnimation() {
        const render = () => {
            this.update();
            this.draw();
            requestAnimationFrame(render);
        };
        requestAnimationFrame(render);
    }

    update() {
        this.time += 0.03;

        // Retrieve real audio frequencies if analyser is active
        let realAudioAmp = 0;
        if ((this.state === 'SPEAKING' || this.state === 'LISTENING') && 
            typeof soundSynth !== 'undefined' && soundSynth.initialized && soundSynth.analyser) {
            soundSynth.analyser.getByteFrequencyData(this.audioData);
            let sum = 0;
            const len = Math.min(32, this.audioData.length);
            for (let i = 0; i < len; i++) {
                sum += this.audioData[i];
            }
            realAudioAmp = (sum / len) / 255;
        } else {
            for (let i = 0; i < this.audioData.length; i++) {
                this.audioData[i] *= 0.9;
            }
        }

        if (this.state === 'SPEAKING') {
            // Soft, organic speech pulsing
            const t = this.time * 2.8;
            let simulated = 0.35 + 0.25 * Math.sin(t) + 0.12 * Math.sin(t * 1.6);
            if (realAudioAmp > 0.05) {
                simulated = realAudioAmp * 1.2;
            }
            this.targetSpeechEnergy = Math.max(0.15, Math.min(1.0, simulated));
            this.pulse = 0.35 + 0.25 * Math.sin(this.time * 3.0);
        } else if (this.state === 'LISTENING') {
            this.targetSpeechEnergy = Math.max(0.08, realAudioAmp * 0.8);
            this.pulse = 0.2 + 0.1 * Math.sin(this.time * 1.5);
        } else if (this.state === 'PROCESSING') {
            this.targetSpeechEnergy = 0.18;
            this.pulse = 0.3 + 0.18 * Math.sin(this.time * 2.5);
        } else {
            // SLEEPING: Gentle ambient breathing
            this.targetSpeechEnergy = 0.02;
            this.pulse = 0.1 + 0.06 * Math.sin(this.time * 1.2);
        }

        // Smooth energy damping
        this.speechEnergy += (this.targetSpeechEnergy - this.speechEnergy) * 0.1;

        const w = this.canvas ? this.canvas.width : 480;
        const cx = w * 0.495;

        // Update particles (allow them to travel continuously upwards right up to the clock at y <= 5)
        for (let i = 0; i < this.particles.length; i++) {
            const p = this.particles[i];
            
            // Gentle organic swaying that slightly converges towards center as it reaches the clock
            const centerPull = (p.y < 120) ? ((cx - p.x) * 0.012) : 0;
            p.x += p.vx + Math.sin(this.time * 1.8 + p.life * 0.04) * 0.3 + centerPull;
            p.y += p.vy;
            p.life++;

            // Only recycle when they reach the clock (y <= 5) or life expires
            if (p.life > p.maxLife || p.y < 5 || p.x < 10 || p.x > w - 10) {
                this.particles[i] = this.createParticle(false);
            }
        }
    }

    draw() {
        if (!this.canvas || !this.ctx) return;
        const w = this.canvas.width;
        const h = this.canvas.height;
        const ctx = this.ctx;

        // Clear canvas (pure transparency)
        ctx.clearRect(0, 0, w, h);

        // Smooth parallax damping
        this.headTurnX += (this.targetTurnX - this.headTurnX) * 0.08;
        this.headTurnY += (this.targetTurnY - this.headTurnY) * 0.08;

        const avatarX = 0;
        const avatarY = h - 520 + 60; // 360
        const avatarSize = w;

        // Subtle 3D parallax tilt & breath
        const breathY = Math.sin(this.time * 1.3) * 2.5;
        const tiltX = this.headTurnX * 9.0;
        const tiltY = this.headTurnY * 6.0 + breathY;

        // 1. DRAW TRANSPARENT BASE ARTWORK
        if (this.imgLoaded && this.img) {
            ctx.drawImage(this.img, avatarX + tiltX, avatarY + tiltY, avatarSize, avatarSize);
            
            // Mask out artifact patch area on the right side if any residual
            const maskX = avatarX + tiltX + avatarSize * 0.72;
            const maskY = avatarY + tiltY + avatarSize * 0.52;
            const maskW = avatarSize * 0.28;
            const maskH = avatarSize * 0.15;
            ctx.clearRect(maskX, maskY, maskW, maskH);
        }

        // Coordinates for the orange core and throat conduit
        const cx = w * 0.495 + tiltX * 0.8;
        const cyCore = avatarY + tiltY + avatarSize * 0.425;
        const throatYStart = avatarY + tiltY + avatarSize * 0.52;
        const chestNexusY = avatarY + tiltY + avatarSize * 0.925;
        const isSpeaking = this.state === 'SPEAKING';

        // 2. ORANGE VOICE CORE PULSING OVERLAY (SOFT & ORGANIC)
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';

        // Radius and intensity based on soft speech pulse
        const rx = avatarSize * (0.125 + this.speechEnergy * 0.035);
        const ry = avatarSize * (0.085 + this.speechEnergy * 0.025);
        const coreAlpha = isSpeaking ? (0.35 + this.speechEnergy * 0.28) : (0.08 + this.pulse * 0.08);

        // Radiant warm amber/orange radial glow (soft golden tones)
        const orangeGlow = ctx.createRadialGradient(cx, cyCore, 2, cx, cyCore, rx * 1.35);
        orangeGlow.addColorStop(0, `rgba(255, 205, 85, ${coreAlpha * 0.85})`);
        orangeGlow.addColorStop(0.35, `rgba(255, 145, 15, ${coreAlpha * 0.75})`);
        orangeGlow.addColorStop(0.7, `rgba(230, 80, 0, ${coreAlpha * 0.35})`);
        orangeGlow.addColorStop(1, 'rgba(200, 50, 0, 0)');

        ctx.fillStyle = orangeGlow;
        ctx.beginPath();
        ctx.ellipse(cx, cyCore, rx * 1.35, ry * 1.35, 0, 0, Math.PI * 2);
        ctx.fill();

        // Delicate horizontal soundwave ribbons across the mouth when speaking
        if (isSpeaking) {
            const numWaves = 5;
            for (let i = 0; i < numWaves; i++) {
                const yOffset = (i - (numWaves - 1) / 2) * (ry * 0.35);
                const waveY = cyCore + yOffset;
                const waveWidth = rx * 2.0 * Math.cos((yOffset / (ry * 1.3)) * (Math.PI / 2));
                
                ctx.beginPath();
                const steps = 32;
                for (let s = 0; s <= steps; s++) {
                    const u = (s / steps) * 2 - 1;
                    const px = cx + u * (waveWidth / 2);
                    const envelope = Math.cos((u * Math.PI) / 2);
                    const waveDisplacement = Math.sin(u * 5.0 - this.time * 4.5 + i * 0.8) * (this.speechEnergy * 2.8) * envelope;
                    const py = waveY + waveDisplacement;

                    if (s === 0) ctx.moveTo(px, py);
                    else ctx.lineTo(px, py);
                }

                const waveAlpha = (0.25 + 0.25 * Math.sin(this.time * 3.0 + i)) * this.speechEnergy;
                ctx.strokeStyle = `rgba(255, 185, 50, ${waveAlpha})`;
                ctx.lineWidth = 1.4;
                ctx.shadowColor = '#e87109';
                ctx.shadowBlur = 5;
                ctx.stroke();
            }

            // Soft gentle expanding ripple ring
            const ringPhase = (this.time * 1.2) % 1;
            const ringRx = rx * (0.9 + ringPhase * 0.7);
            const ringRy = ry * (0.9 + ringPhase * 0.7);
            const ringAlpha = (1 - ringPhase) * 0.3 * this.speechEnergy;
            ctx.strokeStyle = `rgba(255, 160, 25, ${ringAlpha})`;
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.ellipse(cx, cyCore, ringRx, ringRy, 0, 0, Math.PI * 2);
            ctx.stroke();
        }

        // 3. THROAT NERVE CONDUIT (SOFT GLOW)
        const conduitAlpha = isSpeaking ? (0.35 + this.speechEnergy * 0.25) : (0.1 + this.pulse * 0.08);
        const conduitGrad = ctx.createLinearGradient(cx, throatYStart, cx, chestNexusY);
        conduitGrad.addColorStop(0, `rgba(255, 160, 20, ${conduitAlpha})`);
        conduitGrad.addColorStop(0.4, `rgba(255, 110, 0, ${conduitAlpha * 0.85})`);
        conduitGrad.addColorStop(0.85, `rgba(0, 220, 255, ${conduitAlpha * 0.5})`);
        conduitGrad.addColorStop(1, `rgba(255, 255, 255, ${conduitAlpha * 0.7})`);

        ctx.strokeStyle = conduitGrad;
        ctx.lineWidth = isSpeaking ? 1.8 : 1.0;
        ctx.shadowColor = '#e87109';
        ctx.shadowBlur = isSpeaking ? 6 : 2;
        ctx.beginPath();
        ctx.moveTo(cx, throatYStart);
        const jitter = isSpeaking ? Math.sin(this.time * 15) * 1.0 : 0;
        ctx.quadraticCurveTo(cx - 1 + jitter, (throatYStart + chestNexusY) / 2, cx, chestNexusY);
        ctx.stroke();

        // 4. CHEST NEXUS STAR PULSE (MILD)
        const nexusScale = isSpeaking ? (1.0 + this.speechEnergy * 0.3) : (0.9 + this.pulse * 0.1);
        const nexusGrad = ctx.createRadialGradient(cx, chestNexusY, 2, cx, chestNexusY, 20 * nexusScale);
        nexusGrad.addColorStop(0, '#ffffff');
        nexusGrad.addColorStop(0.3, `rgba(0, 240, 255, ${isSpeaking ? 0.75 : 0.5})`);
        nexusGrad.addColorStop(0.7, `rgba(0, 180, 255, ${isSpeaking ? 0.3 : 0.15})`);
        nexusGrad.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = nexusGrad;
        ctx.beginPath();
        ctx.arc(cx, chestNexusY, 20 * nexusScale, 0, Math.PI * 2);
        ctx.fill();

        // 5. EXTENDED FLOATING & RISING PARTICLES STREAMING UP TO THE CLOCK
        for (let i = 0; i < this.particles.length; i++) {
            const p = this.particles[i];
            
            // Fade based on lifetime, and also smoothly fade as it reaches the clock (y < 40)
            const lifeFade = Math.sin((p.life / p.maxLife) * Math.PI);
            const heightFade = p.y < 50 ? Math.max(0.1, p.y / 50) : 1.0;
            const a = p.alpha * lifeFade * heightFade;
            
            if (p.isOrange) {
                ctx.fillStyle = `rgba(255, 175, 35, ${a * (isSpeaking ? 0.85 : 0.55)})`;
                ctx.shadowColor = '#e87109';
                ctx.shadowBlur = 6;
            } else {
                ctx.fillStyle = `rgba(0, 230, 255, ${a * 0.75})`;
                ctx.shadowColor = '#00f0ff';
                ctx.shadowBlur = 5;
            }
            ctx.beginPath();
            ctx.arc(p.x, p.y, p.size * 0.9, 0, Math.PI * 2);
            ctx.fill();
        }

        ctx.restore();
    }
}

// Global reference export
if (typeof window !== 'undefined') {
    window.ArcReactorVisualizer = ArcReactorVisualizer;
    window.HoloAvatarVisualizer = ArcReactorVisualizer;
}
