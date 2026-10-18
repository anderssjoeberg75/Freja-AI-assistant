/**
 * F.R.E.J.A. - Dust ORB No.004 Neural Core Visualizer
 * 
 * Replaces the 2D Arc Reactor with the living particle Dust ORB No.004 (from aqualang.pro).
 * Animates up to 200,000 dust specks through GLSL 3.0 shaders, morphing between
 * states (idle, listening, thinking, speaking, alert) with 3D noise folds,
 * dynamic audio-reactive voice modulation, 3D pointer rotation, and pulse waves.
 */

class DustOrbVisualizer {
    constructor(orbElementId = 'freja-orb') {
        this.orbElementId = orbElementId;
        this.orb = document.getElementById(orbElementId) || document.getElementById('freja-orb');
        this._state = 'SLEEPING';
        this.glowHue = 185;
        this.audioData = new Uint8Array(128);
        this.speechStartTime = 0;
        this.animating = false;

        this.bindEvents();

        if (window.customElements) {
            window.customElements.whenDefined('dust-orb').then(() => {
                this.orb = document.getElementById(this.orbElementId) || document.getElementById('freja-orb');
                this.bindOrbListeners();
                this.syncCurrentState();
                const themeHue = window.FrejaTheme ? window.FrejaTheme.getCurrentThemeHue() : (this.glowHue || 188);
                this.setThemeHue(themeHue);
            });
        }
    }

    /**
     * Map legacy Freja states to Dust Orb states:
     * 'SLEEPING'   -> 'idle'
     * 'LISTENING'  -> 'listening'
     * 'PROCESSING' -> 'thinking'
     * 'SPEAKING'   -> 'speaking'
     * 'ALERT'      -> 'agitated'
     */
    get state() {
        return this._state;
    }

    set state(newState) {
        if (!newState) return;
        const upper = String(newState).toUpperCase();
        this._state = upper;
        this.syncCurrentState();
    }

    syncCurrentState() {
        if (!this.orb) {
            this.orb = document.getElementById(this.orbElementId) || document.getElementById('freja-orb');
        }
        if (!this.orb) return;

        let targetOrbState = 'idle';
        if (this._state === 'LISTENING') {
            targetOrbState = 'listening';
        } else if (this._state === 'PROCESSING' || this._state === 'THINKING') {
            targetOrbState = 'thinking';
        } else if (this._state === 'SPEAKING' || this._state === 'TALKING') {
            targetOrbState = 'speaking';
            this.speechStartTime = performance.now();
        } else if (this._state === 'ALERT' || this._state === 'ERROR' || this._state === 'AGITATED') {
            targetOrbState = 'agitated';
        } else {
            targetOrbState = 'idle';
        }

        try {
            if (typeof this.orb.setState === 'function') {
                this.orb.setState(targetOrbState);
            } else if (window.customElements) {
                window.customElements.whenDefined('dust-orb').then(() => {
                    if (this.orb && typeof this.orb.setState === 'function') {
                        this.orb.setState(targetOrbState);
                    }
                });
            }
        } catch (e) {
            console.warn('[DUST-ORB] Error setting state:', e);
        }
    }

    /**
     * Sets the active theme hue in degrees (0-360).
     */
    setThemeHue(hue) {
        this.glowHue = hue;
        if (this.orb) {
            if (typeof this.orb.setHue === 'function') {
                this.orb.setHue(hue);
            }
            if (typeof this.orb.setLight === 'function') {
                this.orb.setLight(0.85);
            }
        }
    }

    /**
     * Binds click and state listeners on the orb and its container.
     */
    bindEvents() {
        const container = document.getElementById('dust-orb-container') || this.orb;
        if (container) {
            container.addEventListener('click', (e) => {
                if (window.soundSynth) {
                    window.soundSynth.playClick();
                }
                this.triggerReaction();
            });
        }
        this.bindOrbListeners();
    }

    bindOrbListeners() {
        if (!this.orb) return;
        if (this._listenersAttached) return;
        this._listenersAttached = true;

        this.orb.addEventListener('performance', (e) => {
            const s = e.detail;
            const statsEl = document.getElementById('orb-stats');
            if (statsEl && s) {
                const countStr = s.count ? (s.count >= 1000 ? `${Math.round(s.count / 1000)}k` : s.count) : '80k';
                const fpsStr = s.fps ? `${s.fps} fps` : '60 fps';
                statsEl.textContent = `${countStr} specks · ${fpsStr}`;
            }
        });

        this.orb.addEventListener('statechange', (e) => {
            const orbState = e.detail?.state;
            const tagEl = document.getElementById('orb-status-chip');
            if (tagEl && orbState) {
                tagEl.textContent = orbState.toUpperCase();
                tagEl.className = `orb-status-chip status-${orbState}`;
            }
        });
    }

    /**
     * Triggers a momentary impulse pulse wave on the dust orb.
     */
    triggerReaction() {
        if (this.orb && typeof this.orb.pulse === 'function') {
            this.orb.pulse();
        }
    }

    /**
     * Starts the audio analysis and rendering loop for voice reactivity.
     */
    startAnimation() {
        if (this.animating) return;
        this.animating = true;

        const updateAudio = () => {
            if (!this.animating) return;

            if (this.orb && typeof this.orb.setVoiceLevel === 'function') {
                let voiceLevel = 0;

                if (this._state === 'SPEAKING' || this._state === 'LISTENING') {
                    // 1. Try real Web Audio analyser frequencies
                    if (window.soundSynth && window.soundSynth.initialized && window.soundSynth.analyser) {
                        window.soundSynth.analyser.getByteFrequencyData(this.audioData);
                        let sum = 0;
                        for (let i = 0; i < this.audioData.length; i++) {
                            sum += this.audioData[i];
                        }
                        const avg = sum / this.audioData.length;
                        if (avg > 2) {
                            voiceLevel = Math.min(1.0, (avg / 110) * 1.4);
                        }
                    }

                    // 2. If speaking and no analyser signal (e.g., native browser speechSynthesis),
                    // simulate natural human speech cadence with syllabic pauses
                    if (this._state === 'SPEAKING' && voiceLevel === 0) {
                        const t = (performance.now() - this.speechStartTime) / 1000;
                        const word = Math.sin(t * 1.8) > -0.3;
                        if (word) {
                            voiceLevel = Math.max(0, Math.sin(t * 24) * 0.5 + Math.sin(t * 11) * 0.4);
                        }
                    }
                }

                this.orb.setVoiceLevel(voiceLevel);

                const swEl = document.getElementById('orb-soundwave');
                if (swEl) {
                    if (this._state === 'SPEAKING' || this._state === 'LISTENING' || voiceLevel > 0.05) {
                        swEl.classList.add('active');
                    } else {
                        swEl.classList.remove('active');
                    }
                }
            }

            requestAnimationFrame(updateAudio);
        };

        requestAnimationFrame(updateAudio);
    }
}

// Retain ArcReactorVisualizer as an alias so existing code paths maintain full compatibility
const ArcReactorVisualizer = DustOrbVisualizer;
window.DustOrbVisualizer = DustOrbVisualizer;
window.ArcReactorVisualizer = ArcReactorVisualizer;
