/**
 * F.R.E.J.A. - Vocal Recognition & Synthesis (STT/TTS) Engine
 * 
 * Provides webkitSpeechRecognition triggers for hands-free operations
 * and synthesizes voice replies using ElevenLabs neural API models (if key provided)
 * or falls back to native Web SpeechSynthesis voices.
 */

class FrejaSpeechEngine {
    constructor() {
        this.recognition = null;
        this.synth = window.speechSynthesis;
        this.lang = 'sv-SE'; // Standard language (Swedish)
        this.isListening = false;
        this.continuous = true;
        this.voiceIndex = null;
        this.rate = 1.0;
        this.pitch = 1.0;
        this.autoSpeak = true;
        
        // ElevenLabs API Configurations
        this.elevenApiKey = localStorage.getItem("freja_eleven_apikey") || "";
        let savedVoice = localStorage.getItem("freja_eleven_voice");
        if (!savedVoice || savedVoice === "21m00Tcm4TlvDq8ikWAM") {
            savedVoice = "EXAVITQu4vr4xnSDxMaL";
            localStorage.setItem("freja_eleven_voice", savedVoice);
        }
        this.elevenVoice = savedVoice;
        this.elevenCustomVoice = localStorage.getItem("freja_eleven_custom_voice") || "";
        this.activeElevenNode = null;
        
        // Orchestrator callbacks
        this.speechEndCallback = null;
        this.speechStartCallback = null;
        this.transcriptCallback = null;
        this.voiceUpdateCallback = null;
        
        this.initRecognition();
        this.initVoices();
        this.checkBackendConfig();
    }

    /**
     * Checks if ElevenLabs API key is configured on the backend server.
     */
    async checkBackendConfig() {
        try {
            const res = await fetch("/api/keys");
            if (res.ok) {
                const keys = await res.json();
                const elevenVal = keys.freja_eleven_apikey || keys.elevenlabs_api_key;
                if (elevenVal && elevenVal.trim() !== "" && elevenVal !== "e4984cf824dd4f39f489d3dd4ed6f22518700d4ad0f9a8077a7915a85b23b81d") {
                    this.elevenApiKey = "configured";
                    console.log("[SPEECH] ElevenLabs neural speech enabled via backend API key.");
                    return true;
                }
            }
        } catch (e) {
            console.warn("[SPEECH] Backend ElevenLabs check failed:", e);
        }
        return false;
    }

    /**
     * Initializes the Web Speech SpeechRecognition subsystem.
     */
    initRecognition() {
        const SpeechRecognitionClass = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRecognitionClass) {
            console.error("[SPEECH] Speech Recognition not supported in this browser");
            return;
        }

        this.recognition = new SpeechRecognitionClass();
        this.recognition.continuous = true;
        this.recognition.interimResults = false;
        this.recognition.lang = this.lang;

        this.recognition.onstart = () => {
            this.isListening = true;
            console.log("[SPEECH] Recognition started:", this.lang);
            if (this.speechStartCallback) this.speechStartCallback();
        };

        this.recognition.onresult = (event) => {
            const lastIdx = event.results.length - 1;
            const transcript = event.results[lastIdx][0].transcript.trim();
            const confidence = event.results[lastIdx][0].confidence;
            
            console.log(`[SPEECH] Heard: "${transcript}" (Confidence: ${confidence.toFixed(2)})`);
            if (this.transcriptCallback && transcript) {
                this.transcriptCallback(transcript);
            }
        };

        this.recognition.onerror = (event) => {
            console.error("[SPEECH] Recognition error:", event.error);
            if (event.error === 'not-allowed') {
                this.isListening = false;
                if (this.speechEndCallback) this.speechEndCallback();
            }
        };

        this.recognition.onend = () => {
            console.log("[SPEECH] Recognition engine closed");
            // Auto-restart stream if user is still actively keeping the mic active
            if (this.isListening) {
                try {
                    this.recognition.start();
                    console.log("[SPEECH] Automatically restarted recognition");
                } catch (e) {
                    console.warn("[SPEECH] Failed to restart recognition:", e);
                }
            }
        };
    }

    /**
     * Fetches and caches speech synthesizers from the browser.
     */
    initVoices() {
        if (!this.synth) return;
        
        const load = () => {
            this.voices = this.synth.getVoices();
            console.log(`[SPEECH] Loaded ${this.voices.length} synthesized voices`);
            if (this.voiceUpdateCallback) this.voiceUpdateCallback(this.voices);
        };

        load();
        if (this.synth.onvoiceschanged !== undefined) {
            this.synth.onvoiceschanged = load;
        }
    }

    /**
     * Updates active recognition language locale (e.g. 'sv-SE', 'en-US').
     */
    setLanguage(lang) {
        this.lang = lang;
        if (this.recognition) {
            const wasRunning = this.isListening;
            this.stopListening();
            this.recognition.lang = lang;
            if (wasRunning) {
                // Short timeout delay gives browser subsystem sufficient context release time
                setTimeout(() => this.startListening(), 300);
            }
        }
    }

    /**
     * Starts listening to audio input streams.
     */
    startListening() {
        if (!this.recognition) return;
        this.isListening = true;
        try {
            this.recognition.start();
        } catch (e) {
            // Already active
        }
    }

    /**
     * Shuts off microphone capturing streams.
     */
    stopListening() {
        this.isListening = false;
        if (this.recognition) {
            try {
                this.recognition.stop();
            } catch (e) {
                // Already inactive
            }
        }
    }

    /**
     * Cleans raw model text for voice synthesis: strips HTML tags, markdown links/symbols,
     * raw HTTP/HTTPS URLs, and system directive tags for smooth spoken output.
     */
    cleanTextForSpeech(text) {
        if (!text) return "";
        let clean = text;

        // 1. Remove HTML tags
        clean = clean.replace(/<[^>]*>/g, '');

        // 2. Convert markdown links [Label](url) to just Label
        clean = clean.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1');

        // 3. Remove raw HTTP/HTTPS URLs
        clean = clean.replace(/https?:\/\/\S+/gi, '');

        // 4. Remove bracketed directive/system tags e.g. [DIRECTIVE:...], [NEURAL MEMORY...]
        clean = clean.replace(/\[[A-Z0-9_\s:]+\]/gi, '');

        // 5. Remove parentheses left empty by steps 2-4, e.g. "( )" or "(Källa: )" after the
        //    URL inside them was stripped, plus a trailing dangling "Källa:".
        //    "Källa: Google" is the Swedish citation the web-search directive makes Freja emit
        //    (see client/gemini.js), so the Swedish word is matched here on purpose. A complete
        //    "(Källa: Google)" is deliberately left intact and still spoken aloud.
        clean = clean.replace(/\(\s*(Källa:?)?\s*\)/gi, '');
        clean = clean.replace(/\bKälla:\s*(?=$|\.|\n)/gi, '');

        // 6. Remove Markdown formatting symbols (*, _, `, #, ~, >, |)
        clean = clean.replace(/[*_`#~>|]/g, '');

        // 7. Pronunciation helpers for Swedish speech:
        // m/s -> meter per sekund
        clean = clean.replace(/(\b|(?<=\d))m\s*\/\s*s\b/gi, 'meter per sekund');

        // Decimal numbers e.g. 25.5 -> 25 komma 5
        clean = clean.replace(/\b(\d+)\.(\d+)\b/g, '$1 komma $2');

        // °C -> grader celsius
        clean = clean.replace(/\s*°\s*C\b/gi, ' grader celsius');

        // km/h -> kilometer i timmen
        clean = clean.replace(/(\b|(?<=\d))km\s*\/\s*h\b/gi, 'kilometer i timmen');

        // 8. Collapse consecutive spaces and newlines
        clean = clean.replace(/\s+/g, ' ').trim();

        return clean;
    }

    /**
     * Master speak trigger. Chooses ElevenLabs if credentialed, or falls back to SpeechSynthesis natively.
     */
    speak(text) {
        if (!this.autoSpeak) {
            return Promise.resolve();
        }

        // Cancel any active ElevenLabs stream (and its queued chunks) before speaking anew
        this.speechToken = (this.speechToken || 0) + 1;
        if (this.activeElevenNode) {
            try {
                this.activeElevenNode.stop();
            } catch (e) {}
            this.activeElevenNode = null;
        }

        // Suspend speech recognition so F.R.E.J.A. does not hear its own voice feedback
        const wasListening = this.isListening;
        if (wasListening) {
            this.recognition.abort();
        }

        // Stop any currently running native voice
        if (this.synth) {
            this.synth.cancel();
        }

        const cleanText = this.cleanTextForSpeech(text);
        if (!cleanText) {
            return Promise.resolve();
        }

        const elevenEnabled = Boolean(this.elevenApiKey) && this.elevenVoice !== 'off';
        if (elevenEnabled) {
            return this.speakElevenLabs(cleanText, wasListening);
        }

        return this.speakNative(cleanText, wasListening);
    }


    /**
     * Splits text for faster time-to-first-audio: the first sentence(s) up to roughly
     * FIRST_CHUNK_CHARS become their own clip, the rest a second clip. Short texts stay whole.
     */
    splitForSpeech(text) {
        const FIRST_CHUNK_CHARS = 120;
        const MIN_SPLIT_CHARS = 180;
        if (text.length < MIN_SPLIT_CHARS) return [text];
        const sentences = text.match(/[^.!?…]+[.!?…]+["')\]]*\s*|[^.!?…]+$/g) || [text];
        let first = '';
        let i = 0;
        while (i < sentences.length && (first.length < FIRST_CHUNK_CHARS || !first)) {
            first += sentences[i];
            i++;
        }
        const rest = sentences.slice(i).join('').trim();
        return rest ? [first.trim(), rest] : [text];
    }

    /**
     * Speaks via ElevenLabs. Uses the low-latency eleven_turbo_v2_5 model (multilingual,
     * incl. Swedish; ~2.4x faster than eleven_multilingual_v2 in measurements) and fetches
     * all chunks of a long reply in parallel, starting playback as soon as the first is ready.
     */
    speakElevenLabs(text, wasListening) {
        const ELEVEN_MODEL = "eleven_turbo_v2_5";
        return new Promise((resolve) => {
            console.log("[ELEVENLABS] Requesting neural speech synthesis...");
            document.getElementById('vocal-status').textContent = "SPEAKING";
            document.getElementById('vocal-status').classList.add('active');
            if (window.visualizer) {
                window.visualizer.state = 'SPEAKING';
            }

            // A newer speak() call bumps the token; stale chains then stop quietly.
            const token = (this.speechToken = (this.speechToken || 0) + 1);
            const voiceId = this.elevenVoice === 'custom' ? this.elevenCustomVoice : this.elevenVoice;
            const endpoint = `/api/elevenlabs/tts/${voiceId}`;

            const fetchClip = (chunk) => fetch(endpoint, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: chunk,
                    model_id: ELEVEN_MODEL,
                    voice_settings: { stability: 0.55, similarity_boost: 0.75 }
                })
            }).then(async (response) => {
                if (!response.ok) {
                    const errText = await response.text();
                    throw new Error(`HTTP ${response.status}: ${errText}`);
                }
                return response.arrayBuffer();
            });

            const chunks = this.splitForSpeech(text);
            const clips = chunks.map(fetchClip);   // all requests start now, in parallel
            clips.forEach(c => c.catch(() => {}));  // errors are handled where each is awaited

            const finishSpeaking = () => {
                console.log("[ELEVENLABS] Audio playing finished");
                document.getElementById('vocal-status').textContent = wasListening ? "LISTENING" : "STANDBY";
                if (!wasListening) {
                    document.getElementById('vocal-status').classList.remove('active');
                }
                if (window.visualizer) {
                    window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
                }
                if (wasListening) {
                    setTimeout(() => this.startListening(), 200);
                }
                resolve();
            };

            const playClip = async (index) => {
                if (token !== this.speechToken) { resolve(); return; }
                if (index >= clips.length) { finishSpeaking(); return; }
                let arrayBuffer;
                try {
                    arrayBuffer = await clips[index];
                } catch (e) {
                    console.error("[ELEVENLABS] Synthesis failed:", e);
                    if (window.uiController) {
                        window.uiController.writeLog(`ELEVENLABS ERROR: ${e.message.substring(0, 45)}...`, 'err');
                    }
                    // Fall back to the native voice for whatever has not been spoken yet.
                    console.log("[ELEVENLABS] Falling back to native browser speech synthesis");
                    this.speakNative(chunks.slice(index).join(' '), wasListening).then(resolve);
                    return;
                }
                if (token !== this.speechToken) { resolve(); return; }

                if (!soundSynth.initialized) {
                    soundSynth.init();
                }
                soundSynth.resume();

                const audioBuffer = await soundSynth.ctx.decodeAudioData(arrayBuffer);
                const source = soundSynth.ctx.createBufferSource();
                source.buffer = audioBuffer;
                // Connect to visualizer AND main outputs
                source.connect(soundSynth.analyser);
                source.connect(soundSynth.ctx.destination);
                source.onended = () => playClip(index + 1);
                source.start(0);
                this.activeElevenNode = source;
            };

            playClip(0);
        });
    }

    /**
     * Synthesizes responses using the built-in browser SpeechSynthesisUtterance.
     */
    speakNative(text, wasListening) {
        return new Promise((resolve) => {
            if (!this.synth) {
                resolve();
                return;
            }

            const utterance = new SpeechSynthesisUtterance(text);
            utterance.lang = this.lang;
            utterance.rate = this.rate;
            utterance.pitch = this.pitch;

            // Load selected customized voice Index
            if (this.voiceIndex !== null && this.voices[this.voiceIndex]) {
                utterance.voice = this.voices[this.voiceIndex];
            } else {
                // Heuristics matcher: Pick natural online voices if available
                const voicesFiltered = this.voices.filter(v => v.lang.startsWith(this.lang.substring(0, 2)));
                if (voicesFiltered.length > 0) {
                    voicesFiltered.sort((a, b) => {
                        const score = (v) => {
                            const name = v.name.toLowerCase();
                            let s = 0;
                            if (name.includes('natural')) s += 5;
                            if (name.includes('online')) s += 4;
                            if (name.includes('neural')) s += 3;
                            if (name.includes('google')) s += 2;
                            if (name.includes('microsoft')) s += 1;
                            return s;
                        };
                        return score(b) - score(a);
                    });
                    utterance.voice = voicesFiltered[0];
                }
            }

            utterance.onstart = () => {
                console.log("[SPEECH] Speaking response natively...");
                document.getElementById('vocal-status').textContent = "SPEAKING";
                document.getElementById('vocal-status').classList.add('active');
                if (window.visualizer) {
                    window.visualizer.state = 'SPEAKING';
                }
            };

            const finishSpeaking = () => {
                console.log("[SPEECH] Native speaking finished");
                document.getElementById('vocal-status').textContent = wasListening ? "LISTENING" : "STANDBY";
                if (!wasListening) {
                    document.getElementById('vocal-status').classList.remove('active');
                }
                
                if (window.visualizer) {
                    window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
                }

                if (wasListening) {
                    setTimeout(() => {
                        this.startListening();
                    }, 200);
                }
                resolve();
            };

            utterance.onend = finishSpeaking;
            utterance.onerror = (e) => {
                console.warn("[SPEECH] Native utterance error", e);
                finishSpeaking();
            };

            this.synth.speak(utterance);
        });
    }
}
