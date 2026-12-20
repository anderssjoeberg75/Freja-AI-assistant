/**
 * F.R.E.J.A. - Vocal Recognition & Synthesis (STT/TTS) Engine
 * 
 * Provides webkitSpeechRecognition triggers for hands-free operations
 * and synthesizes voice replies using ElevenLabs neural API models (if key provided)
 * or falls back to native Web SpeechSynthesis voices.
 */

/**
 * Trims digital leading and trailing silence from synthesized audio buffers (e.g. Edge TTS / VoiceStudio MP3 frames)
 * so that sequential clips and sentences flow seamlessly without robotic dead air.
 */
function trimAudioSilence(buffer, threshold = 0.005) {
    if (!buffer || !buffer.numberOfChannels || !window.soundSynth?.ctx) return buffer;
    try {
        const numChannels = buffer.numberOfChannels;
        const length = buffer.length;
        const sampleRate = buffer.sampleRate;
        const channel0 = buffer.getChannelData(0);
        const channel1 = numChannels > 1 ? buffer.getChannelData(1) : null;

        const isSilent = (idx) => {
            if (Math.abs(channel0[idx]) >= threshold) return false;
            if (channel1 && Math.abs(channel1[idx]) >= threshold) return false;
            return true;
        };

        let start = 0;
        while (start < length && isSilent(start)) {
            start++;
        }
        let end = length - 1;
        while (end > start && isSilent(end)) {
            end--;
        }

        // Leave a slight 5ms padding so natural consonants/breaths aren't clipped
        const pad = Math.floor(sampleRate * 0.005);
        start = Math.max(0, start - pad);
        end = Math.min(length, end + pad);

        if (start >= end || (start === 0 && end === length - 1)) {
            return buffer;
        }

        const trimmedLen = end - start;
        const trimmed = soundSynth.ctx.createBuffer(numChannels, trimmedLen, sampleRate);
        for (let i = 0; i < numChannels; i++) {
            trimmed.copyToChannel(buffer.getChannelData(i).subarray(start, end), i);
        }
        return trimmed;
    } catch (e) {
        return buffer;
    }
}

class FrejaSpeechEngine {
    constructor() {
        this.recognition = null;
        this.synth = window.speechSynthesis;
        this.lang = 'sv-SE'; // Standard language (Swedish)
        this.isListening = false;
        this.isSpeaking = false;
        this.bargeInEnabled = localStorage.getItem("freja_barge_in") !== "false";
        this.continuous = true;
        this.voiceIndex = null;
        this.rate = 1.0;
        this.pitch = 1.0;
        this.autoSpeak = true;
        
        // ElevenLabs API Configurations
        this.elevenApiKey = localStorage.getItem("freja_eleven_apikey") || "";
        let savedVoice = localStorage.getItem("freja_eleven_voice");
        if (!savedVoice || savedVoice === "21m00Tcm4TlvDq8ikWAM" || savedVoice === "EXAVITQu4vr4xnSDxMaL" || savedVoice === "aSLKtNoVBZlxQEMsnGL2" || savedVoice.includes("Gunilla") || savedVoice === "voicestudio:Jarvis") {
            savedVoice = "wDsJlOXPqcvIUKdLXjDs";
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
        this.recognition.interimResults = true;
        this.recognition.lang = this.lang;

        // Faster turn-taking: the browser's own end-of-speech detection often waits 1-2 s
        // before marking a result final. After EARLY_SUBMIT_MS without new words we send the
        // interim text ourselves and restart the session (abort() discards the late final
        // result for that utterance, so it is never delivered twice). Only armed while Freja
        // is silent, so her own voice picked up by the mic can never be submitted.
        const EARLY_SUBMIT_MS = 450;
        this.pendingTranscript = '';
        this.silenceTimer = null;

        const handleFinalTranscript = (transcript, confidence) => {
            const conf = confidence > 0 ? confidence.toFixed(2) : 'early';
            console.log(`[SPEECH] Heard: "${transcript}" (Confidence: ${conf})`);
            // If the user only said a single stop keyword to silence Freja, don't send it as a new LLM query
            const onlyStopWord = /^(stopp|tyst|sluta|avbryt|stop|quiet)[.!?\s]*$/i.test(transcript);
            if (onlyStopWord) {
                this.stopSpeaking("stop-command");
                return;
            }
            if (this.transcriptCallback) {
                this.transcriptCallback(transcript);
            }
        };

        this.submitEarly = () => {
            this.silenceTimer = null;
            const text = this.pendingTranscript;
            this.pendingTranscript = '';
            if (!text || text.length < 2 || this.isSpeaking) return;
            console.log("[SPEECH] Silence detected - submitting without waiting for the final result");
            try { this.recognition.abort(); } catch (e) { /* not running */ }
            handleFinalTranscript(text, 0);
        };

        this.cancelEarlySubmit = () => {
            clearTimeout(this.silenceTimer);
            this.silenceTimer = null;
            this.pendingTranscript = '';
        };

        this.recognition.onstart = () => {
            this.isListening = true;
            console.log("[SPEECH] Recognition started:", this.lang);
            if (this.speechStartCallback) this.speechStartCallback();
        };

        this.recognition.onresult = (event) => {
            for (let i = event.resultIndex; i < event.results.length; i++) {
                const res = event.results[i];
                const transcript = (res[0]?.transcript || "").trim();
                const confidence = res[0]?.confidence || 0;
                if (!transcript) continue;

                // Barge-in (full-duplex voice interrupt):
                // If Freja is currently speaking and the user speaks an interrupt command or >=2 words,
                // immediately cut off speech output so Freja listens to the user.
                if (this.isSpeaking && this.bargeInEnabled) {
                    const lower = transcript.toLowerCase();
                    const words = lower.split(/\s+/).filter(Boolean);
                    const isInterruptKeyword = /\b(stopp|vänta|tyst|avbryt|sluta|freja|hörru|hallå|stop|wait|hold on)\b/i.test(lower);
                    if (isInterruptKeyword || words.length >= 2 || res.isFinal) {
                        console.log(`[SPEECH] Barge-in detected ("${transcript}") — interrupting speech output.`);
                        this.stopSpeaking("voice-barge-in");
                        if (window.uiController) {
                            window.uiController.writeLog(`BARGE-IN INTERRUPT: "${transcript}"`, "warn");
                        }
                    }
                }

                if (res.isFinal) {
                    // With barge-in off the microphone also hears Freja's own voice; never
                    // submit that as a new user query (self-transcription loop, #45).
                    if (this.isSpeaking && !this.bargeInEnabled) {
                        this.cancelEarlySubmit();
                        continue;
                    }
                    // The browser finalised first - use its (slightly more accurate) text.
                    this.cancelEarlySubmit();
                    handleFinalTranscript(transcript, confidence);
                } else if (!this.isSpeaking) {
                    this.pendingTranscript = transcript;
                    clearTimeout(this.silenceTimer);
                    this.silenceTimer = setTimeout(this.submitEarly, EARLY_SUBMIT_MS);
                }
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
        if (this.cancelEarlySubmit) this.cancelEarlySubmit();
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
     * Immediately interrupts any ongoing ElevenLabs or native speech playback (Barge-In).
     */
    /**
     * Wraps a playback promise so stopSpeaking() can resolve it. Interrupting playback used to
     * clear onended and leave `await speak()` hanging forever, which skipped the memory write
     * for that exchange (#49).
     */
    _interruptible(executor) {
        if (!this._pendingPlayback) this._pendingPlayback = new Set();
        return new Promise((resolve, reject) => {
            let settled = false;
            const done = (value) => {
                if (settled) return;
                settled = true;
                this._pendingPlayback.delete(done);
                resolve(value);
            };
            this._pendingPlayback.add(done);
            try {
                const maybe = executor(done, reject);
                if (maybe && typeof maybe.catch === 'function') {
                    maybe.catch(err => { console.warn("[SPEECH] Playback failed:", err); done(); });
                }
            } catch (err) {
                console.warn("[SPEECH] Playback failed:", err);
                done();
            }
        });
    }

    stopSpeaking(reason = "manual") {
        if (this._pendingPlayback && this._pendingPlayback.size) {
            for (const done of Array.from(this._pendingPlayback)) done();
        }
        this.speechToken = (this.speechToken || 0) + 1;
        this.speechQueue = [];
        this.isDrainingQueue = false;
        this.isSpeaking = false;
        if (this.activeElevenNode) {
            try {
                if (typeof this.activeElevenNode.stopSource === 'function') {
                    this.activeElevenNode.stopSource();
                } else {
                    this.activeElevenNode.onended = null;
                    this.activeElevenNode.stop();
                }
            } catch (e) {}
            this.activeElevenNode = null;
        }
        if (this.synth) {
            try {
                this.synth.cancel();
            } catch (e) {}
        }
        const vocalStatus = document.getElementById('vocal-status');
        if (vocalStatus) {
            vocalStatus.textContent = this.isListening ? "LISTENING" : "STANDBY";
            if (!this.isListening) vocalStatus.classList.remove('active');
        }
        if (window.visualizer) {
            window.visualizer.state = this.isListening ? 'LISTENING' : 'SLEEPING';
        }
        console.log(`[SPEECH] Speech output stopped (${reason})`);
    }

    /**
     * Pre-fetches and pre-decodes the audio for a text chunk so it is ready in memory
     * before the previous clip finishes playing, eliminating network pauses between sentences.
     */
    async prepareAudio(text) {
        const activePreset = localStorage.getItem("freja_persona_preset");
        const activePersona = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[activePreset] : null;

        let engine = null;
        if (activePersona && activePersona.voiceEngine) {
            engine = activePersona.voiceEngine;
        } else if (this.elevenVoice && (this.elevenVoice.startsWith('voicestudio:') || this.elevenVoice === 'voicestudio')) {
            engine = 'voicestudio';
        } else if (this.elevenVoice && (this.elevenVoice.startsWith('edge:') || this.elevenVoice.startsWith('sv-SE-') || this.elevenVoice.startsWith('en-GB-') || this.elevenVoice.startsWith('en-US-'))) {
            engine = 'edge';
        } else if (Boolean(this.elevenApiKey) && this.elevenVoice !== 'off') {
            engine = 'elevenlabs';
        } else {
            engine = 'edge';
        }

        if (engine === 'voicestudio') {
            let vsVoice = 'Jarvis';
            if (activePersona && activePersona.voiceEngine === 'voicestudio' && activePersona.voiceId) {
                vsVoice = activePersona.voiceId.replace('voicestudio:', '');
            } else if (this.elevenVoice && this.elevenVoice.startsWith('voicestudio:')) {
                vsVoice = this.elevenVoice.replace('voicestudio:', '');
            } else if (this.elevenCustomVoice) {
                vsVoice = this.elevenCustomVoice;
            }

            const res = await fetch('/api/voicestudio/tts', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text, voice: vsVoice })
            });
            if (!res.ok) throw new Error(`VoiceStudio TTS HTTP ${res.status}`);
            const arrayBuf = await res.arrayBuffer();
            if (!soundSynth.initialized) soundSynth.init();
            soundSynth.resume();
            const raw = await soundSynth.ctx.decodeAudioData(arrayBuf);
            return { type: 'audioBuffer', buffer: trimAudioSilence(raw, 0.005) };
        }

        if (engine === 'edge') {
            let edgeVoice = 'sv-SE-SofieNeural';
            if (activePersona && activePersona.voiceEngine === 'edge' && activePersona.voiceId) {
                edgeVoice = activePersona.voiceId.replace('edge:', '');
            } else if (this.elevenVoice) {
                edgeVoice = this.elevenVoice.replace('edge:', '');
            }
            const pitch = (activePersona && activePersona.pitch) || (edgeVoice === 'sv-SE-MattiasNeural' ? '-2Hz' : '-6Hz');
            const rate = (activePersona && activePersona.rate) || (edgeVoice === 'sv-SE-MattiasNeural' ? '+3%' : '-3%');

            const res = await fetch('/api/edge/tts', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text, voice: edgeVoice, pitch, rate })
            });
            if (!res.ok) throw new Error(`Edge TTS HTTP ${res.status}`);
            const arrayBuf = await res.arrayBuffer();
            if (!soundSynth.initialized) soundSynth.init();
            soundSynth.resume();
            const raw = await soundSynth.ctx.decodeAudioData(arrayBuf);
            return { type: 'audioBuffer', buffer: trimAudioSilence(raw, 0.005) };
        }

        if (engine === 'elevenlabs') {
            const ELEVEN_MODEL = "eleven_flash_v2_5";
            const voiceId = (activePersona && activePersona.voiceId)
                ? activePersona.voiceId
                : (this.elevenVoice === 'custom' ? this.elevenCustomVoice : this.elevenVoice);
            if (voiceId) {
                const res = await fetch(`/api/elevenlabs/tts/${voiceId}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        text,
                        model_id: ELEVEN_MODEL,
                        voice_settings: { stability: 0.55, similarity_boost: 0.75 }
                    })
                });
                if (!res.ok) throw new Error(`ElevenLabs TTS HTTP ${res.status}`);
                const arrayBuf = await res.arrayBuffer();
                if (!soundSynth.initialized) soundSynth.init();
                soundSynth.resume();
                const raw = await soundSynth.ctx.decodeAudioData(arrayBuf);
                return { type: 'audioBuffer', buffer: trimAudioSilence(raw, 0.005) };
            }
        }

        return { type: 'text', text };
    }

    /**
     * Plays a pre-decoded AudioBuffer immediately via Web Audio API.
     */
    playAudioBuffer(audioBuffer) {
        return this._interruptible((resolve) => {
            if (!soundSynth.initialized) soundSynth.init();
            soundSynth.resume();

            const sessionToken = this.speechToken;
            const vocalStatus = document.getElementById('vocal-status');
            if (vocalStatus) {
                vocalStatus.textContent = "SPEAKING";
                vocalStatus.classList.add('active');
            }
            if (window.visualizer) window.visualizer.state = 'SPEAKING';
            this.isSpeaking = true;

            const source = soundSynth.ctx.createBufferSource();
            source.buffer = audioBuffer;
            source.connect(soundSynth.analyser);
            source.connect(soundSynth.ctx.destination);
            
            let isEnded = false;
            const endPlayback = () => {
                if (isEnded) return;
                isEnded = true;
                if (this.activeElevenNode === source) this.activeElevenNode = null;
                resolve();
            };

            source.onended = endPlayback;
            source.stopSource = () => {
                try {
                    source.onended = null;
                    source.stop();
                } catch (e) {}
                endPlayback();
            };

            try {
                source.start(0);
                this.activeElevenNode = source;
            } catch (err) {
                console.error("[SPEECH] playAudioBuffer start error:", err);
                endPlayback();
            }
        });
    }

    /**
     * Master speak trigger. Pre-fetches audio immediately and queues for gapless streaming playback.
     */
    speak(text) {
        if (!this.autoSpeak) {
            return Promise.resolve();
        }

        const cleanText = this.cleanTextForSpeech(text);
        if (!cleanText) {
            return Promise.resolve();
        }

        this.speechQueue = this.speechQueue || [];
        const sessionToken = (this.speechToken = this.speechToken || 1);

        // Pre-fetch in parallel immediately so audio arrives before previous sentence ends
        const audioPromise = this.prepareAudio(cleanText).catch(err => {
            console.warn("[SPEECH] Pre-fetch error, falling back to executeUtterance:", err);
            return { type: 'text', text: cleanText };
        });

        return this._interruptible((resolve) => {
            this.speechQueue.push({ text: cleanText, audioPromise, sessionToken, resolve });
            this.drainQueue();
        });
    }

    async drainQueue() {
        if (this.isDrainingQueue) return;
        this.isDrainingQueue = true;

        while (this.speechQueue && this.speechQueue.length > 0) {
            const item = this.speechQueue.shift();
            if (item.sessionToken !== this.speechToken) {
                if (item.resolve) item.resolve();
                continue;
            }

            try {
                const prepared = await item.audioPromise;
                if (item.sessionToken !== this.speechToken) {
                    if (item.resolve) item.resolve();
                    continue;
                }

                if (prepared && prepared.type === 'audioBuffer' && prepared.buffer) {
                    await this.playAudioBuffer(prepared.buffer);
                } else {
                    await this.executeUtterance(item.text);
                }
            } catch (err) {
                console.warn("[SPEECH] Utterance execution failed:", err);
            }
            if (item.resolve) item.resolve();
        }

        this.isDrainingQueue = false;
        this.isSpeaking = false;
        const wasListening = this.isListening;
        const vocalStatus = document.getElementById('vocal-status');
        if (vocalStatus) {
            vocalStatus.textContent = wasListening ? "LISTENING" : "STANDBY";
            if (!wasListening) vocalStatus.classList.remove('active');
        }
        if (window.visualizer) {
            window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
        }
        if (wasListening && !this.isListening) {
            setTimeout(() => this.startListening(), 200);
        }
    }

    executeUtterance(cleanText) {
        const wasListening = this.isListening;
        // Only suspend recognition while speaking if Barge-In is disabled
        if (wasListening && !this.bargeInEnabled && this.recognition) {
            this.recognition.abort();
        }

        this.isSpeaking = true;
        if (this.cancelEarlySubmit) this.cancelEarlySubmit();   // never submit text heard before Freja spoke

        const activePreset = localStorage.getItem("freja_persona_preset");
        const activePersona = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[activePreset] : null;

        // Determine voice engine: Active persona configuration takes strict precedence
        let engine = null;
        if (activePersona && activePersona.voiceEngine) {
            engine = activePersona.voiceEngine;
        } else if (this.elevenVoice && (this.elevenVoice.startsWith('voicestudio:') || this.elevenVoice === 'voicestudio')) {
            engine = 'voicestudio';
        } else if (this.elevenVoice && (this.elevenVoice.startsWith('edge:') || this.elevenVoice.startsWith('sv-SE-') || this.elevenVoice.startsWith('en-GB-') || this.elevenVoice.startsWith('en-US-'))) {
            engine = 'edge';
        } else if (Boolean(this.elevenApiKey) && this.elevenVoice !== 'off') {
            engine = 'elevenlabs';
        } else {
            engine = 'edge';
        }

        if (engine === 'voicestudio') {
            let vsVoice = 'Jarvis';
            if (activePersona && activePersona.voiceEngine === 'voicestudio' && activePersona.voiceId) {
                vsVoice = activePersona.voiceId.replace('voicestudio:', '');
            } else if (this.elevenVoice && this.elevenVoice.startsWith('voicestudio:')) {
                vsVoice = this.elevenVoice.replace('voicestudio:', '');
            } else if (this.elevenCustomVoice) {
                vsVoice = this.elevenCustomVoice;
            }
            return this.speakVoiceStudio(cleanText, wasListening, vsVoice);
        }

        if (engine === 'elevenlabs' && !this.elevenApiKey) {
            engine = 'edge';
        }

        if (engine === 'edge') {
            const fallbackEnglish = (activePersona && activePersona.id === 'tars') ? 'en-GB-RyanNeural' : 'en-GB-SoniaNeural';
            let edgeVoice = fallbackEnglish;
            if (activePersona && activePersona.voiceEngine === 'edge' && activePersona.voiceId) {
                edgeVoice = activePersona.voiceId.replace('edge:', '');
            } else if (this.elevenVoice) {
                edgeVoice = this.elevenVoice.replace('edge:', '');
            }
            if (!/^[a-z]{2}-[A-Z]{2}-/.test(edgeVoice)) {
                edgeVoice = fallbackEnglish;
            }
            const pitch = (activePersona && activePersona.pitch) || (edgeVoice === 'sv-SE-MattiasNeural' ? '-2Hz' : '-2Hz');
            const rate = (activePersona && activePersona.rate) || (edgeVoice === 'sv-SE-MattiasNeural' ? '+3%' : '+0%');
            return this.speakEdgeTts(cleanText, wasListening, edgeVoice, pitch, rate);
        }

        if (engine === 'elevenlabs') {
            return this.speakElevenLabs(cleanText, wasListening);
        }

        return this.speakNative(cleanText, wasListening);
    }


    /**
     * Splits text for faster time-to-first-audio: the first sentence(s) up to roughly
     * FIRST_CHUNK_CHARS become their own clip, the rest a second clip. Short texts stay whole.
     */
    splitForSpeech(text) {
        // Keep responses under 700 characters in a single continuous audio stream
        // This eliminates all pauses and network gaps between sentences!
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
        const ELEVEN_MODEL = "eleven_flash_v2_5";
        return this._interruptible((resolve) => {
            console.log("[ELEVENLABS] Requesting neural speech synthesis...");
            document.getElementById('vocal-status').textContent = "SPEAKING";
            document.getElementById('vocal-status').classList.add('active');
            if (window.visualizer) {
                window.visualizer.state = 'SPEAKING';
            }

            const sessionToken = (this.speechToken = this.speechToken || 1);
            const activePreset = localStorage.getItem("freja_persona_preset");
            const activePersona = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[activePreset] : null;
            const voiceId = (activePersona && activePersona.voiceId)
                ? activePersona.voiceId
                : (this.elevenVoice === 'custom' ? this.elevenCustomVoice : this.elevenVoice);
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
                    let errMsg = `HTTP ${response.status}`;
                    try {
                        const parsed = JSON.parse(errText);
                        if (parsed.detail?.code === "quota_exceeded" || parsed.detail?.status === "quota_exceeded") {
                            errMsg = "ElevenLabs månadskvot är slut (endast 6 tecken kvar)";
                        } else if (parsed.detail?.message) {
                            errMsg = parsed.detail.message;
                        }
                    } catch (_) {
                        errMsg = errText;
                    }
                    throw new Error(errMsg);
                }
                return response.arrayBuffer();
            });

            const chunks = this.splitForSpeech(text);
            const clips = chunks.map(fetchClip);   // all requests start now, in parallel
            clips.forEach(c => c.catch(() => {}));  // errors are handled where each is awaited

            const finishSpeaking = () => {
                if (!this.speechQueue || this.speechQueue.length === 0) {
                    this.isSpeaking = false;
                    document.getElementById('vocal-status').textContent = wasListening ? "LISTENING" : "STANDBY";
                    if (!wasListening) {
                        document.getElementById('vocal-status').classList.remove('active');
                    }
                    if (window.visualizer) {
                        window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
                    }
                    if (wasListening && !this.isListening) {
                        setTimeout(() => this.startListening(), 200);
                    }
                }
                resolve();
            };

            const playClip = async (index) => {
                if (this.speechToken !== sessionToken) { resolve(); return; }
                if (index >= clips.length) { finishSpeaking(); return; }
                let arrayBuffer;
                try {
                    arrayBuffer = await clips[index];
                } catch (e) {
                    console.error("[ELEVENLABS] Synthesis failed:", e);
                    if (window.uiController) {
                        const isQuota = e.message.includes("månadskvot");
                        window.uiController.writeLog(isQuota ? `[TTS] ${e.message} — växlar till reservröst` : `ELEVENLABS ERROR: ${e.message.substring(0, 45)}...`, isQuota ? 'warn' : 'err');
                    }
                    // Fall back to Edge TTS English neural synthesis
                    console.log("[ELEVENLABS] Falling back to Edge TTS English neural synthesis");
                    const activePreset = localStorage.getItem("freja_persona_preset");
                    const activePersona = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[activePreset] : null;
                    const fbVoice = (activePersona && activePersona.id === 'tars') ? 'en-GB-RyanNeural' : 'en-GB-SoniaNeural';
                    const fbPitch = (activePersona && activePersona.pitch) || (fbVoice === 'en-GB-RyanNeural' ? '-2Hz' : '-2Hz');
                    const fbRate = (activePersona && activePersona.rate) || '+0%';
                    this.speakEdgeTts(chunks.slice(index).join(' '), wasListening, fbVoice, fbPitch, fbRate).then(resolve);
                    return;
                }
                if (this.speechToken !== sessionToken) { resolve(); return; }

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
     * Speaks via Microsoft Edge Neural TTS.
     * High-fidelity, native Swedish neural voices, zero-cost, unlimited characters.
     */
    speakEdgeTts(text, wasListening, voice = "en-GB-SoniaNeural", pitch = "-2Hz", rate = "+0%") {
        return this._interruptible((resolve) => {
            console.log(`[EDGE-TTS] Requesting neural speech synthesis (${voice}, pitch: ${pitch})...`);
            document.getElementById('vocal-status').textContent = "SPEAKING";
            document.getElementById('vocal-status').classList.add('active');
            if (window.visualizer) {
                window.visualizer.state = 'SPEAKING';
            }

            const sessionToken = (this.speechToken = this.speechToken || 1);
            const endpoint = `/api/edge/tts`;

            const fetchClip = (chunk) => fetch(endpoint, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: chunk,
                    voice: voice,
                    pitch: pitch,
                    rate: rate
                })
            }).then(async (response) => {
                if (!response.ok) {
                    const errText = await response.text();
                    throw new Error(`HTTP ${response.status}: ${errText}`);
                }
                return response.arrayBuffer();
            });

            // Pre-fetch and pre-decode all chunks into trimmed AudioBuffers in parallel
            // so playback between sentence clips transitions instantly with 0ms gap
            const fetchAndDecode = async (chunk) => {
                const arrayBuffer = await fetchClip(chunk);
                if (!soundSynth.initialized) soundSynth.init();
                soundSynth.resume();
                const rawBuffer = await soundSynth.ctx.decodeAudioData(arrayBuffer);
                return trimAudioSilence(rawBuffer);
            };

            const chunks = this.splitForSpeech(text);
            const decodedClips = chunks.map(fetchAndDecode);
            decodedClips.forEach(c => c.catch(() => {}));

            const finishSpeaking = () => {
                if (!this.speechQueue || this.speechQueue.length === 0) {
                    this.isSpeaking = false;
                    document.getElementById('vocal-status').textContent = wasListening ? "LISTENING" : "STANDBY";
                    if (!wasListening) {
                        document.getElementById('vocal-status').classList.remove('active');
                    }
                    if (window.visualizer) {
                        window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
                    }
                    if (wasListening && !this.isListening) {
                        setTimeout(() => this.startListening(), 200);
                    }
                }
                resolve();
            };

            const playClip = async (index) => {
                if (this.speechToken !== sessionToken) { resolve(); return; }
                if (index >= decodedClips.length) { finishSpeaking(); return; }
                let audioBuffer;
                try {
                    audioBuffer = await decodedClips[index];
                } catch (e) {
                    console.error("[EDGE-TTS] Synthesis failed:", e);
                    if (window.uiController) {
                        window.uiController.writeLog(`EDGE-TTS ERROR: ${e.message.substring(0, 45)}...`, 'err');
                    }
                    console.log("[EDGE-TTS] Falling back to native browser speech synthesis");
                    this.speakNative(chunks.slice(index).join(' '), wasListening).then(resolve);
                    return;
                }
                if (this.speechToken !== sessionToken) { resolve(); return; }

                if (!soundSynth.initialized) {
                    soundSynth.init();
                }
                soundSynth.resume();

                const source = soundSynth.ctx.createBufferSource();
                source.buffer = audioBuffer;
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
     * Speaks via local VoiceStudio server (192.168.107.15:3900).
     * Zero-cost, local GPU-accelerated neural TTS.
     */
    speakVoiceStudio(text, wasListening, voice = "alloy") {
        return this._interruptible((resolve) => {
            console.log(`[VOICESTUDIO] Requesting local speech synthesis (voice: ${voice}) from 192.168.107.15:3900...`);
            document.getElementById('vocal-status').textContent = "SPEAKING";
            document.getElementById('vocal-status').classList.add('active');
            if (window.visualizer) {
                window.visualizer.state = 'SPEAKING';
            }

            const sessionToken = (this.speechToken = this.speechToken || 1);
            const endpoint = `/api/voicestudio/tts`;

            const fetchClip = (chunk) => fetch(endpoint, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: chunk,
                    voice: voice
                })
            }).then(async (response) => {
                if (!response.ok) {
                    const errText = await response.text();
                    throw new Error(`HTTP ${response.status}: ${errText}`);
                }
                return response.arrayBuffer();
            });

            // Pre-fetch and pre-decode all chunks into trimmed AudioBuffers in parallel
            // so playback between sentence clips transitions instantly with 0ms gap
            const fetchAndDecode = async (chunk) => {
                const arrayBuffer = await fetchClip(chunk);
                if (!soundSynth.initialized) soundSynth.init();
                soundSynth.resume();
                const rawBuffer = await soundSynth.ctx.decodeAudioData(arrayBuffer);
                return trimAudioSilence(rawBuffer);
            };

            const chunks = this.splitForSpeech(text);
            const decodedClips = chunks.map(fetchAndDecode);
            decodedClips.forEach(c => c.catch(() => {}));

            const finishSpeaking = () => {
                if (!this.speechQueue || this.speechQueue.length === 0) {
                    this.isSpeaking = false;
                    document.getElementById('vocal-status').textContent = wasListening ? "LISTENING" : "STANDBY";
                    if (!wasListening) {
                        document.getElementById('vocal-status').classList.remove('active');
                    }
                    if (window.visualizer) {
                        window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
                    }
                    if (wasListening && !this.isListening) {
                        setTimeout(() => this.startListening(), 200);
                    }
                }
                resolve();
            };

            const playClip = async (index) => {
                if (this.speechToken !== sessionToken) { resolve(); return; }
                if (index >= decodedClips.length) { finishSpeaking(); return; }
                let audioBuffer;
                try {
                    audioBuffer = await decodedClips[index];
                } catch (e) {
                    console.error("[VOICESTUDIO] Synthesis failed:", e);
                    if (window.uiController) {
                        window.uiController.writeLog(`VOICESTUDIO ERROR: ${e.message.substring(0, 45)}...`, 'err');
                    }
                    console.log("[VOICESTUDIO] Falling back to Edge TTS English neural synthesis");
                    const activePreset = localStorage.getItem("freja_persona_preset");
                    const activePersona = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[activePreset] : null;
                    const fbVoice = (activePersona && activePersona.id === 'tars') ? 'en-GB-RyanNeural' : 'en-GB-SoniaNeural';
                    const fbPitch = (activePersona && activePersona.pitch) || '-2Hz';
                    const fbRate = (activePersona && activePersona.rate) || '+0%';
                    this.speakEdgeTts(chunks.slice(index).join(' '), wasListening, fbVoice, fbPitch, fbRate).then(resolve);
                    return;
                }
                if (this.speechToken !== sessionToken) { resolve(); return; }

                if (!soundSynth.initialized) {
                    soundSynth.init();
                }
                soundSynth.resume();

                try {
                    const source = soundSynth.ctx.createBufferSource();
                    source.buffer = audioBuffer;
                    source.connect(soundSynth.analyser);
                    source.connect(soundSynth.ctx.destination);
                    source.onended = () => playClip(index + 1);
                    source.start(0);
                    this.activeElevenNode = source;
                } catch (decodeErr) {
                    console.error("[VOICESTUDIO] Audio play error:", decodeErr);
                    playClip(index + 1);
                }
            };

            playClip(0);
        });
    }

    /**
     * Synthesizes responses using the built-in browser SpeechSynthesisUtterance.
     */
    speakNative(text, wasListening) {
        return this._interruptible((resolve) => {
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
                this.isSpeaking = false;
                console.log("[SPEECH] Native speaking finished");
                document.getElementById('vocal-status').textContent = wasListening ? "LISTENING" : "STANDBY";
                if (!wasListening) {
                    document.getElementById('vocal-status').classList.remove('active');
                }
                
                if (window.visualizer) {
                    window.visualizer.state = wasListening ? 'LISTENING' : 'SLEEPING';
                }

                if (wasListening && !this.isListening) {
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
