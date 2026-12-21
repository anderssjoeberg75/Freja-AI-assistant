/**
 * F.R.E.J.A. - JARVIS Holographic Core & Technical Reticle Visualizer Controller
 *
 * Bridges Freja's conversational states (SLEEPING, LISTENING, PROCESSING, SPEAKING, ALERT)
 * and Web Audio frequency analyser to the <jarvis-orb> holographic core (and remains
 * backward-compatible with <dust-orb>, DustOrbVisualizer, and ArcReactorVisualizer).
 */

class JarvisOrbVisualizer {
    constructor(orbElementId = 'freja-orb') {
        this.orbElementId = orbElementId;
        this.orb = document.getElementById(orbElementId) || document.getElementById('freja-orb');
        this._state = 'SLEEPING';
        this.glowHue = 194;
        this.audioData = new Uint8Array(128);
        this.speechStartTime = 0;
        this.animating = false;

        this.bindEvents();

        if (window.customElements) {
            const tagName = (this.orb && this.orb.tagName) ? this.orb.tagName.toLowerCase() : 'jarvis-orb';
            window.customElements.whenDefined(tagName).then(() => {
                this.orb = document.getElementById(this.orbElementId) || document.getElementById('freja-orb');
                this.bindOrbListeners();
                this.syncCurrentState();
                const themeHue = window.FrejaTheme ? window.FrejaTheme.getCurrentThemeHue() : (this.glowHue || 194);
                this.setThemeHue(themeHue);
            });
        }
    }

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
        }

        try {
            if (typeof this.orb.setState === 'function') {
                this.orb.setState(targetOrbState);
            } else if (window.customElements) {
                const tagName = (this.orb && this.orb.tagName) ? this.orb.tagName.toLowerCase() : 'jarvis-orb';
                window.customElements.whenDefined(tagName).then(() => {
                    if (this.orb && typeof this.orb.setState === 'function') {
                        this.orb.setState(targetOrbState);
                    }
                });
            }
        } catch (e) {
            console.warn('[JARVIS-ORB] Error setting state:', e);
        }
    }

    setThemeHue(hue) {
        this.glowHue = hue;
        if (this.orb) {
            if (typeof this.orb.setHue === 'function') {
                this.orb.setHue(hue);
            }
            if (typeof this.orb.setLight === 'function') {
                this.orb.setLight(0.88);
            }
        }
    }

    bindEvents() {
        const container = document.getElementById('dust-orb-container') || this.orb;
        if (container) {
            container.addEventListener('click', () => {
                if (window.soundSynth) {
                    window.soundSynth.playClick();
                }
                this.triggerReaction();
            });
        }
        this.bindOrbListeners();
    }

    bindOrbListeners() {
        if (!this.orb || this._listenersAttached) return;
        this._listenersAttached = true;

        this.orb.addEventListener('performance', (e) => {
            const s = e.detail;
            const statsEl = document.getElementById('orb-stats');
            if (statsEl && s) {
                const countStr = s.count ? (s.count >= 1000 ? `${Math.round(s.count / 1000)}k` : s.count) : '16k';
                const fpsStr = s.fps ? `${s.fps} fps` : '60 fps';
                statsEl.textContent = `${countStr} particles · ${fpsStr}`;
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

    triggerReaction() {
        if (this.orb && typeof this.orb.pulse === 'function') {
            this.orb.pulse();
        }
    }

    startAnimation() {
        if (this.animating) return;
        this.animating = true;

        const updateAudio = () => {
            if (!this.animating) return;

            if (this.orb && typeof this.orb.setVoiceLevel === 'function') {
                let voiceLevel = 0;
                let hasRealSpectrum = false;

                if (this._state === 'SPEAKING' || this._state === 'LISTENING') {
                    if (window.soundSynth && window.soundSynth.initialized && window.soundSynth.analyser) {
                        window.soundSynth.analyser.getByteFrequencyData(this.audioData);
                        let sum = 0;
                        for (let i = 0; i < this.audioData.length; i++) {
                            sum += this.audioData[i];
                        }
                        const avg = sum / this.audioData.length;
                        if (avg > 2) {
                            voiceLevel = Math.min(1.0, (avg / 105) * 1.45);
                            hasRealSpectrum = true;
                            if (typeof this.orb.setSpectrum === 'function') {
                                this.orb.setSpectrum(this.audioData);
                            }
                        }
                    }

                    if (this._state === 'SPEAKING' && voiceLevel === 0) {
                        const t = (performance.now() - this.speechStartTime) / 1000;
                        const word = Math.sin(t * 1.8) > -0.3;
                        if (word) {
                            voiceLevel = Math.max(0, Math.sin(t * 24) * 0.5 + Math.sin(t * 11) * 0.4);
                        }
                    }

                    if (!hasRealSpectrum && voiceLevel > 0 && typeof this.orb.setSpectrum === 'function') {
                        const t = performance.now() / 1000;
                        for (let i = 0; i < this.audioData.length; i++) {
                            this.audioData[i] = Math.max(0, Math.min(255, Math.round(
                                voiceLevel * 185 * (0.5 + 0.5 * Math.sin(t * 16 + i * 0.45))
                            )));
                        }
                        this.orb.setSpectrum(this.audioData);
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

const DustOrbVisualizer = JarvisOrbVisualizer;
const ArcReactorVisualizer = JarvisOrbVisualizer;
window.JarvisOrbVisualizer = JarvisOrbVisualizer;
window.DustOrbVisualizer = DustOrbVisualizer;
window.ArcReactorVisualizer = ArcReactorVisualizer;
