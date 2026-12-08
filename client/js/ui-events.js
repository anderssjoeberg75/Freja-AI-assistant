/**
 * F.R.E.J.A. UI Controller - Event Bindings Module
 */
FrejaUIController.prototype.bindEvents = function () {
    if (this._eventsBound) return;
    this._eventsBound = true;

    const self = this;

    // Unlock Web Audio context cleanly upon the first genuine user gesture (click, key, touch)
    const unlockAudio = () => {
        try {
            if (window.soundSynth) {
                if (!soundSynth.initialized) {
                    soundSynth.init();
                }
                soundSynth.resume();
            }
        } catch (e) {
            console.warn("[AUDIO] Audio unlock error:", e);
        }
    };
    ['click', 'keydown', 'touchstart'].forEach(evt => {
        document.addEventListener(evt, unlockAudio, { once: true, passive: true });
    });

    const startInterface = () => {
        self.writeLog("COGNITIVE SERVICES LINKING ACTIVE", "sys");
        self.writeLog("SPEECH RECOGNITION ONLINE [SV-SE]", "sys");

        // Populate camera selection inputs dropdown
        try {
            self.loadCameraDevices();
        } catch (e) {
            console.warn("[CAMERA] Device load warning:", e);
        }

        // Initiate Dust Orb visualizer animations
        try {
            if (typeof DustOrbVisualizer !== 'undefined') {
                window.visualizer = new DustOrbVisualizer('freja-orb');
                window.visualizer.setThemeHue(self.getCurrentThemeHue());
                window.visualizer.startAnimation();
            } else if (typeof ArcReactorVisualizer !== 'undefined') {
                window.visualizer = new ArcReactorVisualizer('freja-orb');
                window.visualizer.setThemeHue(self.getCurrentThemeHue());
                window.visualizer.startAnimation();
            }
        } catch (e) {
            console.warn("[VISUALIZER] Orb init warning:", e);
        }

        // Ask permission for microphone in background
        try {
            soundSynth.getMicrophoneStream().then(() => {
                self.writeLog("MICROPHONE CORE ACQUIRED. DYNAMIC EQUALIZER LINKED", "sys");
            }).catch(() => {
                self.writeLog("MICROPHONE DENIED. RUNNING SPEECH VIA MANUAL WRITING", "warn");
            });
        } catch (e) {
            console.warn("[AUDIO] Mic stream request error:", e);
        }

        // Greet User post boot-up sequence
        setTimeout(() => {
            const langEl = document.getElementById('select-lang-quick');
            const sv = langEl ? langEl.value === 'sv-SE' : true;

            if (self.hasLoadedHistory) {
                const resumeMsg = sv
                    ? "Välkommen tillbaka. Chattsession återupptagen."
                    : "Welcome back. Chat session resumed.";
                self.speech.speak(resumeMsg);
                self.writeLog("SESSION RESUMED. CHAT HISTORY SYNCHRONIZED.", "sys");
                return;
            }

            const startMsg = sv
                ? "System aktiverat. Alla nätverksprotokoll online. Hur kan jag hjälpa dig idag?"
                : "Systems fully engaged. AI diagnostic matrix secure. How may I assist you today?";

            self.appendChatMessage("assistant", startMsg);
            self.speech.speak(startMsg);
        }, 1000);
    };

    // Start client interface directly on page load
    startInterface();

    // Voice Microphone Activation Toggle Button
    const btnMic = document.getElementById('btn-mic');

    // Clicking the Dust Orb (mouse or hand-control pinch) toggles listening like the mic button.
    const frejaOrb = document.getElementById('freja-orb');
    if (frejaOrb && btnMic) {
        frejaOrb.addEventListener('orb-click', () => btnMic.click());
    }
    if (btnMic) {
        btnMic.addEventListener('click', () => {
            soundSynth.playClick();
            if (self.speech.isListening) {
                self.speech.stopListening();
                btnMic.classList.remove('listening');
                const vocalStatus = document.getElementById('vocal-status');
                if (vocalStatus) { vocalStatus.textContent = "STANDBY"; vocalStatus.classList.remove('active'); }
                if (window.visualizer) window.visualizer.state = 'SLEEPING';
                const voiceHint = document.getElementById('voice-hint');
                if (voiceHint) voiceHint.textContent = "Voice control off";
                const voiceBars = document.getElementById('voice-bars');
                if (voiceBars) voiceBars.classList.remove('active');
                self.writeLog("VOICE COGNITION DEACTIVATED", "warn");
            } else {
                soundSynth.getMicrophoneStream().then(() => {
                    self.speech.startListening();
                    btnMic.classList.add('listening');
                    const vocalStatus = document.getElementById('vocal-status');
                    if (vocalStatus) { vocalStatus.textContent = "LISTENING"; vocalStatus.classList.add('active'); }
                    if (window.visualizer) window.visualizer.state = 'LISTENING';

                    const sv = self.speech.lang === 'sv-SE';
                    const voiceHint = document.getElementById('voice-hint');
                    if (voiceHint) voiceHint.textContent = sv ? "Jag lyssnar... Prata nu" : "Listening... Speak now";
                    const voiceBars = document.getElementById('voice-bars');
                    if (voiceBars) voiceBars.classList.add('active');
                    self.writeLog("VOICE INTERFACE COGNITION SECURED", "sys");
                }).catch(() => {
                    self.writeLog("CANNOT INITIALIZE VOICE ENGINE: NO MICROPHONE ACCESS", "err");
                    soundSynth.playError();
                });
            }
        });
    }

    // Speech transcript callback trigger
    this.speech.transcriptCallback = (text) => {
        if (window.FrejaFaceAuth && window.FrejaFaceAuth.state && window.FrejaFaceAuth.state.isLocked) return;
        self.writeLog(`HEARD: "${text}"`, "user");
        self.appendChatMessage("user", text, true);
        self.enqueueUserQuery(text);
    };

    // Text query send form actions
    const textQueryInput = document.getElementById('text-query');
    const btnSendText = document.getElementById('btn-send-text');

    const submitTextQuery = () => {
        const query = textQueryInput.value.trim();
        if (!query) return;

        textQueryInput.value = "";
        soundSynth.playClick();

        self.writeLog(`QUERY SUBMITTED: "${query}"`, "user");
        self.appendChatMessage("user", query, true);
        self.enqueueUserQuery(query);
    };

    btnSendText.addEventListener('click', submitTextQuery);
    textQueryInput.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') submitTextQuery();
    });

    // Language select triggers
    const langQuick = document.getElementById('select-lang-quick');
    langQuick.addEventListener('change', () => {
        const selected = langQuick.value;
        self.speech.setLanguage(selected);
        localStorage.setItem("freja_lang", selected);
        self.writeLog(`V.O.C.A.L. SYSTEM LANGUAGE SWITCHED TO: ${selected}`, "sys");
        soundSynth.playClick();
    });

    // Auto-Speak checkbox triggers
    const chkAutospeak = document.getElementById('chk-autospeak');
    chkAutospeak.addEventListener('change', () => {
        self.speech.autoSpeak = chkAutospeak.checked;
        localStorage.setItem("freja_autospeak", chkAutospeak.checked);
        soundSynth.playClick();
    });

    // Webcam Camera input select options changes
    const selectCamera = document.getElementById('select-camera');
    if (selectCamera) {
        selectCamera.addEventListener('focus', () => {
            if (selectCamera.options.length <= 1) {
                self.loadCameraDevices();
            }
        });
        selectCamera.addEventListener('change', () => {
            const val = selectCamera.value;
            localStorage.setItem("freja_camera_device_id", val);
            self.startCameraStream(val);
        });
    }

    // Auto optics checkbox event listener
    const chkAutoOptics = document.getElementById('chk-auto-optics');
    if (chkAutoOptics) {
        chkAutoOptics.addEventListener('change', () => {
            localStorage.setItem("freja_auto_optics", chkAutoOptics.checked);
            soundSynth.playClick();
            self.writeLog(`OPTICS AUTO-STREAM: ${chkAutoOptics.checked ? "ON" : "OFF"}`, "sys");
        });
    }

    // Collapsible panels handler (Neural Optics Scanner & Neural Chat Hub)
    const updateMainGridState = () => {
        const hudMain = document.querySelector('.hud-main');
        if (!hudMain) return;
        const panelOptics = document.getElementById('panel-optics');
        const panelChat = document.getElementById('panel-chat');
        const opticsCollapsed = panelOptics?.classList.contains('is-collapsed') || false;
        const chatCollapsed = panelChat?.classList.contains('is-collapsed') || false;

        hudMain.classList.toggle('both-collapsed', opticsCollapsed && chatCollapsed);
        hudMain.classList.toggle('optics-collapsed', opticsCollapsed && !chatCollapsed);
        hudMain.classList.toggle('chat-collapsed', chatCollapsed && !opticsCollapsed);

        // Notify Dust Orb and Visualizer to center/resize immediately
        setTimeout(() => {
            window.dispatchEvent(new Event('resize'));
        }, 100);
    };

    const setupCollapsiblePanel = (panelId, btnId) => {
        const panel = document.getElementById(panelId);
        const btn = document.getElementById(btnId);
        if (!panel) return;

        const togglePanel = (e) => {
            if (e) {
                if (e.target.closest('#btn-clear-chat')) return;
                e.stopPropagation();
            }
            const isCollapsed = panel.classList.toggle('is-collapsed');
            if (btn) {
                const icon = btn.querySelector('i');
                if (icon) {
                    icon.className = isCollapsed ? 'fa-solid fa-chevron-down' : 'fa-solid fa-chevron-up';
                }
                btn.setAttribute('title', isCollapsed ? 'Expandera panel' : 'Fäll ihop panel');
            }
            try { soundSynth.playClick(); } catch (err) {}
            const panelName = panelId.replace('panel-', '').toUpperCase();
            self.writeLog(`${panelName} PANEL ${isCollapsed ? 'COLLAPSED' : 'EXPANDED'}`, "sys");
            updateMainGridState();
        };

        if (btn) {
            btn.addEventListener('click', togglePanel);
        }

        const header = panel.querySelector('.panel-header');
        if (header) {
            header.addEventListener('click', (e) => {
                if (panel.classList.contains('is-collapsed') || e.target.closest('h2, .icon-accent')) {
                    togglePanel(e);
                }
            });
        }
    };

    setupCollapsiblePanel('panel-optics', 'btn-toggle-optics');
    setupCollapsiblePanel('panel-intel', 'btn-toggle-intel');
    setupCollapsiblePanel('panel-chat', 'btn-toggle-chat');

    // Clear Chat button click trigger
    const btnClearChat = document.getElementById('btn-clear-chat');
    if (btnClearChat) {
        btnClearChat.addEventListener('click', () => {
            soundSynth.playError();
            if (confirm("Clear the chat history? This removes the messages from the screen and resets the conversation context.")) {
                self.gemini.clearHistory();
                fetch('/api/chat/clear', { method: 'POST' }).catch(e => console.error(e));
                const chatHistory = document.getElementById('chat-history');
                chatHistory.innerHTML = `
                    <div class="chat-msg system-msg">
                        <div class="msg-sender">[SYS]</div>
                        <div class="msg-content">Conversation context reset. Chat cleared.</div>
                    </div>
                `;
                self.writeLog("NEURAL CONTEXT RESET & CHAT CLEARED", "sys");
                self.hasLoadedHistory = false;
            }
        });
    }

    // Test Voice button click trigger (Native Web Speech)
    const btnTestVoice = document.getElementById('btn-test-voice');
    if (btnTestVoice) {
        btnTestVoice.addEventListener('click', () => {
            soundSynth.playClick();
            const sv = self.speech.lang === 'sv-SE';
            const testMsg = sv
                ? "Detta är en testsekvens för Frejas standardröst."
                : "This is a diagnostic vocal sequence for Freya.";
            self.speech.speakNative(testMsg);
        });
    }

    // Test ElevenLabs Voice button click trigger
    const btnTestElevenVoice = document.getElementById('btn-test-eleven-voice');
    if (btnTestElevenVoice) {
        btnTestElevenVoice.addEventListener('click', () => {
            soundSynth.playClick();
            const selectElevenVoiceEl = document.getElementById('select-eleven-voice');
            if (selectElevenVoiceEl) {
                self.speech.elevenVoice = selectElevenVoiceEl.value;
            }
            const inputCustomEl = document.getElementById('input-eleven-custom-voice');
            if (inputCustomEl) {
                self.speech.elevenCustomVoice = inputCustomEl.value.trim();
            }
            const sv = self.speech.lang === 'sv-SE';
            const testMsg = sv
                ? "Hej Anders! Detta är en testsekvens med Frejas röstsystem."
                : "Hello Anders! This is a test sequence for Freja's speech synthesis.";
            self.speech.speak(testMsg);
        });
    }

    // GitHub Code Update & Server Restart Button
    const btnUpdateGithub = document.getElementById('btn-update-github');
    if (btnUpdateGithub) {
        btnUpdateGithub.addEventListener('click', async () => {
            soundSynth.playClick();
            if (!confirm("Hämta senaste koden från GitHub (git pull) och starta om servern?")) {
                return;
            }

            self.writeLog("HÄMTAR SENASTE KOD FRÅN GITHUB (GIT PULL)...", "sys");
            btnUpdateGithub.disabled = true;
            btnUpdateGithub.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>';

            try {
                const token = localStorage.getItem('freja_access_token') || "";
                const headers = { 'Content-Type': 'application/json' };
                if (token) headers['X-Freja-Token'] = token;

                const res = await fetch('/api/system/update', {
                    method: 'POST',
                    headers: headers
                });

                const data = await res.json().catch(() => ({}));
                if (res.ok && data.status === 'success') {
                    self.writeLog(`KODUPPDATERING LYCKADES: ${data.message || 'Servern startar om...'}`, "sys");
                    soundSynth.playNotify();
                    self.pollClientRestart();
                } else {
                    const msg = data.detail || data.message || res.statusText || 'Gick inte att hämta koden';
                    self.writeLog(`FEL VID KODHÄMTNING: ${msg}`, "err");
                    soundSynth.playError();
                    alert(`Fel vid kodhämtning: ${msg}${data.log ? '\n\nLogg:\n' + data.log : ''}`);
                    btnUpdateGithub.disabled = false;
                    btnUpdateGithub.innerHTML = '<i class="fa-brands fa-github"></i>';
                }
            } catch (err) {
                self.writeLog(`NÄTVERKSFEL VID KODHÄMTNING: ${err.message}`, "err");
                soundSynth.playError();
                alert(`Nätverksfel vid kodhämtning: ${err.message}`);
                btnUpdateGithub.disabled = false;
                btnUpdateGithub.innerHTML = '<i class="fa-brands fa-github"></i>';
            }
        });
    }

    // Open settings modal
    const btnSettings = document.getElementById('btn-settings');
    const modalSettings = document.getElementById('modal-settings');
    const btnCloseSettings = document.getElementById('btn-close-settings');

    btnSettings.addEventListener('click', () => {
        soundSynth.playClick();
        modalSettings.classList.add('active');
        if (typeof self.refreshBackendControlStatus === 'function') {
            self.refreshBackendControlStatus();
        }
    });

    btnCloseSettings.addEventListener('click', () => {
        soundSynth.playClick();
        modalSettings.classList.remove('active');
    });

    // Quick persona switch button in the HUD header
    const btnPersonaQuick = document.getElementById('btn-persona-quick');
    const selectPersonaPreset = document.getElementById('select-persona-preset');
    const badgePersona = document.getElementById('active-persona-badge');
    const textareaPersona = document.getElementById('textarea-persona');

    const applyPersona = (presetKey) => {
        const presets = window.FREJA_PERSONA_PRESETS || {};
        const config = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[presetKey] : null;
        const text = presets[presetKey] || presets.tars || "";
        localStorage.setItem("freja_persona_preset", presetKey);
        localStorage.setItem("freja_speech_persona", text);
        if (selectPersonaPreset) selectPersonaPreset.value = presetKey;
        if (badgePersona) {
            badgePersona.textContent = config ? config.badge : presetKey.toUpperCase();
        }
        if (textareaPersona) textareaPersona.value = text;
        if (self.gemini) self.gemini.systemPrompt = text;

        // If the persona has a dedicated voice configuration, activate it
        if (config && config.voiceId && self.speech) {
            if (config.voiceEngine === 'edge' || !config.voiceEngine) {
                self.speech.edgeVoice = config.voiceId;
                self.speech.voiceEngine = "edge";
                self.speech.elevenVoice = "edge:" + config.voiceId;
                localStorage.setItem("freja_voice_engine", "edge");
                localStorage.setItem("freja_edge_voice", config.voiceId);
                localStorage.setItem("freja_eleven_voice", "edge:" + config.voiceId);
                const selectVoiceEngine = document.getElementById('select-voice-engine');
                if (selectVoiceEngine) selectVoiceEngine.value = "edge";
                const selectEdgeVoice = document.getElementById('select-edge-voice');
                if (selectEdgeVoice) selectEdgeVoice.value = config.voiceId;
                const selectElevenVoiceEl = document.getElementById('select-eleven-voice');
                if (selectElevenVoiceEl) selectElevenVoiceEl.value = "edge:" + config.voiceId;
            } else if (config.voiceEngine === 'voicestudio') {
                self.speech.voiceEngine = "voicestudio";
                const vId = config.voiceId.startsWith('voicestudio:') ? config.voiceId : ("voicestudio:" + config.voiceId);
                self.speech.elevenVoice = vId;
                localStorage.setItem("freja_voice_engine", "voicestudio");
                localStorage.setItem("freja_eleven_voice", vId);
                const selectElevenVoiceEl = document.getElementById('select-eleven-voice');
                if (selectElevenVoiceEl) selectElevenVoiceEl.value = vId;
            } else {
                self.speech.voiceEngine = "elevenlabs";
                self.speech.elevenVoice = config.voiceId;
                localStorage.setItem("freja_voice_engine", "elevenlabs");
                localStorage.setItem("freja_eleven_voice", config.voiceId);
                const selectElevenVoiceEl = document.getElementById('select-eleven-voice');
                if (selectElevenVoiceEl) {
                    const optExists = Array.from(selectElevenVoiceEl.options).some(o => o.value === config.voiceId);
                    if (optExists) selectElevenVoiceEl.value = config.voiceId;
                }
            }
        }

        // Visual sound & feedback
        if (window.soundSynth) soundSynth.playNotify();
        if (window.visualizer) {
            const hues = { classic: 205, tars: 188, mentor: 42 };
            window.visualizer.setThemeHue(hues[presetKey] !== undefined ? hues[presetKey] : 205);
            window.visualizer.triggerReaction();
        }
        const personaDisplayName = config ? config.name : presetKey.toUpperCase();
        self.writeLog(`PERSONA PROFILE ENGAGED: ${personaDisplayName}`, "sys");
    };

    if (btnPersonaQuick) {
        btnPersonaQuick.addEventListener('click', () => {
            const available = Object.keys(window.FREJA_PERSONAS || { classic: 1, tars: 1, mentor: 1 });
            const current = localStorage.getItem("freja_persona_preset") || "tars";
            const currentIdx = available.indexOf(current);
            const next = available[(currentIdx + 1) % available.length] || "tars";
            applyPersona(next);
        });
    }

    if (selectPersonaPreset) {
        selectPersonaPreset.addEventListener('change', () => {
            if (selectPersonaPreset.value !== 'custom') {
                applyPersona(selectPersonaPreset.value);
            }
        });
    }

    // Backend system logs toggle & refresh in settings modal
    const detailsSystemLogs = document.getElementById('details-system-logs');
    if (detailsSystemLogs) {
        detailsSystemLogs.addEventListener('toggle', () => {
            if (detailsSystemLogs.open && typeof self.loadBackendSystemLogs === 'function') {
                self.loadBackendSystemLogs();
            }
        });
    }
    const btnRefreshSystemLogs = document.getElementById('btn-refresh-system-logs');
    if (btnRefreshSystemLogs) {
        btnRefreshSystemLogs.addEventListener('click', () => {
            soundSynth.playClick();
            if (typeof self.loadBackendSystemLogs === 'function') {
                self.loadBackendSystemLogs();
            }
        });
    }

    // Mobile Token QR Code inside Settings
    const btnShowTokenQr = document.getElementById('btn-show-token-qr');
    const btnCloseTokenQr = document.getElementById('btn-close-token-qr');
    const adminQrModal = document.getElementById('admin-qr-modal');
    if (btnShowTokenQr && adminQrModal) {
        btnShowTokenQr.addEventListener('click', async () => {
            soundSynth.playClick();
            try {
                const res = await fetch('/api/system/token-qr');
                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    alert(err.detail || 'Kunde inte generera QR-kod.');
                    return;
                }
                const blob = await res.blob();
                if (window._frejaQrUrl) URL.revokeObjectURL(window._frejaQrUrl);
                window._frejaQrUrl = URL.createObjectURL(blob);
                const img = document.getElementById('admin-qr-img');
                if (img) img.src = window._frejaQrUrl;
                adminQrModal.style.display = 'block';
            } catch (e) {
                alert('Kunde inte generera QR-kod.');
            }
        });
    }
    if (btnCloseTokenQr && adminQrModal) {
        btnCloseTokenQr.addEventListener('click', () => {
            soundSynth.playClick();
            adminQrModal.style.display = 'none';
            if (window._frejaQrUrl) {
                URL.revokeObjectURL(window._frejaQrUrl);
                window._frejaQrUrl = null;
            }
        });
    }

    // Helper function to wire password visibility toggling with accessible aria-label
    function wireToggleVisibility(btnId, inputId) {
        const btn = document.getElementById(btnId);
        const input = document.getElementById(inputId);
        if (btn && input) {
            btn.setAttribute('aria-label', 'Visa/dölj lösenord');
            btn.addEventListener('click', () => {
                if (window.soundSynth) soundSynth.playClick();
                if (input.type === 'password') {
                    input.type = 'text';
                    btn.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
                } else {
                    input.type = 'password';
                    btn.innerHTML = '<i class="fa-solid fa-eye"></i>';
                }
            });
        }
    }

    // Toggle Access Token and API Keys visibility masks
    wireToggleVisibility('btn-toggle-access-token', 'input-access-token');
    wireToggleVisibility('btn-toggle-key', 'key-gemini_api_key');
    wireToggleVisibility('btn-toggle-claude-key', 'key-claude_api_key');
    wireToggleVisibility('btn-toggle-eleven-key', 'key-elevenlabs_api_key');
    wireToggleVisibility('btn-toggle-mem0-settings-key', 'key-mem0_api_key');
    wireToggleVisibility('btn-toggle-instagram-secret', 'key-freja_instagram_client_secret');
    wireToggleVisibility('btn-toggle-mem0-key', 'input-mem0-key');

    // Toggle Memory Vault Overlay modal
    const btnMemory = document.getElementById('btn-memory');
    const modalMemory = document.getElementById('modal-memory');
    const btnCloseMemory = document.getElementById('btn-close-memory');

    if (btnMemory && modalMemory) {
        btnMemory.addEventListener('click', () => {
            soundSynth.playClick();
            modalMemory.classList.add('active');
            self.loadMemoryVaultUI();
        });
    }

    if (btnCloseMemory && modalMemory) {
        btnCloseMemory.addEventListener('click', () => {
            soundSynth.playClick();
            modalMemory.classList.remove('active');
        });
    }


    // Save Memory API Settings from Memory modal
    const btnSaveMemoryApi = document.getElementById('btn-save-memory-api');
    if (btnSaveMemoryApi) {
        btnSaveMemoryApi.addEventListener('click', async () => {
            soundSynth.playClick();

            const mem0Key = document.getElementById('input-mem0-key').value.trim();
            const mem0Enabled = document.getElementById('chk-use-mem0').checked;

            self.memory.saveSettings(mem0Key, mem0Enabled);

            // Only send the key when one was typed. After a reload the field is empty (the key
            // stays on the server), and posting "" here used to wipe the stored key (#32).
            // Clearing keys on purpose goes through the explicit reset button instead.
            if (mem0Key) {
                await self.saveKeysToServer({ freja_mem0_apikey: mem0Key });
                self.memory.setServerConfigured(true);
            }

            self.writeLog("NEURAL MEMORY CONFIGURATION SECURED", "sys");
            soundSynth.playNotify();
        });
    }

    // Toggle Google Calendar API config password visibility
    wireToggleVisibility('btn-toggle-google-calendar-secret', 'input-google-calendar-client-secret');
    wireToggleVisibility('btn-toggle-google-calendar-token', 'input-google-calendar-refresh-token');

    // Save Google Calendar API settings from Google Calendar modal
    const btnSaveGoogleCalendarApi = document.getElementById('btn-save-google-calendar-api');
    if (btnSaveGoogleCalendarApi) {
        btnSaveGoogleCalendarApi.addEventListener('click', async () => {
            soundSynth.playClick();

            const googleClientId = document.getElementById('input-google-calendar-client-id').value.trim();
            const googleClientSecret = document.getElementById('input-google-calendar-client-secret').value;
            const googleRefreshToken = document.getElementById('input-google-calendar-refresh-token').value;

            localStorage.setItem("freja_google_calendar_client_id", googleClientId);
            // Secrets are saved on the server only, never in localStorage (#37).
            localStorage.removeItem("freja_google_calendar_client_secret");
            localStorage.removeItem("freja_google_calendar_refresh_token");

            const chkGoogleCalendar = document.getElementById('chk-tool-manage_google_calendar');
            if (chkGoogleCalendar) {
                const isAllowed = chkGoogleCalendar.checked;
                localStorage.setItem("freja_tool_manage_google_calendar_allowed", isAllowed);

                const capGoogleCalendar = document.getElementById('cap-google_calendar');
                if (capGoogleCalendar) {
                    if (isAllowed) {
                        capGoogleCalendar.classList.add('active');
                    } else {
                        capGoogleCalendar.classList.remove('active');
                    }
                }
            }

            // Save keys to secure SQLite database (permission flag included so the
            // backend, the authoritative enforcement point, sees the same grant).
            await self.saveKeysToServer({
                freja_google_calendar_client_id: googleClientId,
                freja_google_calendar_client_secret: googleClientSecret,
                freja_google_calendar_refresh_token: googleRefreshToken,
                freja_tool_manage_google_calendar_allowed: String(chkGoogleCalendar ? chkGoogleCalendar.checked : false)
            });

            self.writeLog("GOOGLE CALENDAR API CONFIGURATION SECURED", "sys");
            soundSynth.playNotify();
        });
    }

    // Toggle Google Calendar Dashboard Modal
    const btnGoogleCalendar = document.getElementById('btn-google-calendar');
    const modalGoogleCalendar = document.getElementById('modal-google-calendar');
    const btnCloseGoogleCalendar = document.getElementById('btn-close-google-calendar');

    if (btnGoogleCalendar && modalGoogleCalendar && btnCloseGoogleCalendar) {
        btnGoogleCalendar.addEventListener('click', () => {
            soundSynth.playClick();
            modalGoogleCalendar.classList.add('active');

            // Clear any leftover edit states in form on open
            document.getElementById('google-calendar-input-id').value = '';
            document.getElementById('google-calendar-input-summary').value = '';
            document.getElementById('google-calendar-input-description').value = '';
            document.getElementById('google-calendar-input-location').value = '';

            const now = new Date();
            const startISO = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
            document.getElementById('google-calendar-input-start').value = startISO;

            const nextHour = new Date(new Date().getTime() + 60 * 60 * 1000);
            const endISO = new Date(nextHour.getTime() - nextHour.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
            document.getElementById('google-calendar-input-end').value = endISO;

            const btnSave = document.getElementById('btn-save-google-calendar-manual');
            if (btnSave) btnSave.innerHTML = `<i class="fa-solid fa-floppy-disk"></i> SAVE EVENT`;

            const btnCancel = document.getElementById('btn-cancel-google-calendar-edit');
            if (btnCancel) btnCancel.style.display = "none";

            self.loadGoogleCalendarDashboardUI();
        });

        btnCloseGoogleCalendar.addEventListener('click', () => {
            soundSynth.playClick();
            modalGoogleCalendar.classList.remove('active');
        });
    }

    // Save manual Google Calendar entry
    const btnSaveGoogleCalendarManual = document.getElementById('btn-save-google-calendar-manual');
    if (btnSaveGoogleCalendarManual) {
        btnSaveGoogleCalendarManual.addEventListener('click', async () => {
            const summary = document.getElementById('google-calendar-input-summary').value.trim();
            const startTime = document.getElementById('google-calendar-input-start').value;
            const endTime = document.getElementById('google-calendar-input-end').value;

            if (!summary || !startTime || !endTime) {
                self.writeLog("CALENDAR FAILURE: TITEL OCH TIDER SAKNAS", "err");
                soundSynth.playError();
                alert("A title, start time and end time are required.");
                return;
            }
            soundSynth.playClick();

            const eventId = document.getElementById('google-calendar-input-id').value;
            const payload = {
                summary: summary,
                start_time: startTime,
                end_time: endTime,
                description: document.getElementById('google-calendar-input-description').value.trim(),
                location: document.getElementById('google-calendar-input-location').value.trim()
            };

            if (eventId) {
                payload.id = parseInt(eventId);
            }

            self.writeLog(`SAVING CALENDAR EVENT: "${summary}"`, "sys");
            try {
                const res = await fetch('/api/google_calendar/data', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const resData = await res.json();
                if (res.ok && resData.status === 'success') {
                    self.writeLog("CALENDAR EVENT SECURED IN DATABASE", "sys");
                    soundSynth.playNotify();
                    self.loadGoogleCalendarDashboardUI();

                    // Clear form input fields
                    document.getElementById('google-calendar-input-id').value = '';
                    document.getElementById('google-calendar-input-summary').value = '';
                    document.getElementById('google-calendar-input-description').value = '';
                    document.getElementById('google-calendar-input-location').value = '';

                    const btnSave = document.getElementById('btn-save-google-calendar-manual');
                    if (btnSave) btnSave.innerHTML = `<i class="fa-solid fa-floppy-disk"></i> SAVE EVENT`;

                    const btnCancel = document.getElementById('btn-cancel-google-calendar-edit');
                    if (btnCancel) btnCancel.style.display = "none";
                } else {
                    throw new Error(resData.message || "Unknown error");
                }
            } catch (err) {
                self.writeLog(`CALENDAR SAVE ERROR: ${err.message}`, "err");
                soundSynth.playError();
            }
        });
    }

    // Cancel Google Calendar edit operation
    const btnCancelGoogleCalendarEdit = document.getElementById('btn-cancel-google-calendar-edit');
    if (btnCancelGoogleCalendarEdit) {
        btnCancelGoogleCalendarEdit.addEventListener('click', () => {
            soundSynth.playClick();
            document.getElementById('google-calendar-input-id').value = '';
            document.getElementById('google-calendar-input-summary').value = '';
            document.getElementById('google-calendar-input-description').value = '';
            document.getElementById('google-calendar-input-location').value = '';

            const btnSave = document.getElementById('btn-save-google-calendar-manual');
            if (btnSave) btnSave.innerHTML = `<i class="fa-solid fa-floppy-disk"></i> SAVE EVENT`;

            btnCancelGoogleCalendarEdit.style.display = "none";
        });
    }

    // Sync Google Calendar from dashboard
    const btnSyncGoogleCalendarDashboard = document.getElementById('btn-sync-google_calendar-dashboard');
    if (btnSyncGoogleCalendarDashboard) {
        btnSyncGoogleCalendarDashboard.addEventListener('click', async () => {
            soundSynth.playClick();
            self.writeLog("INITIATING GOOGLE CALENDAR SYNCHRONIZATION", "sys");
            try {
                const res = await fetch('/api/google_calendar/sync');
                const resData = await res.json();
                if (res.ok && resData.status === 'syncing') {
                    self.pollSyncStatus('google_calendar');
                } else {
                    throw new Error(resData.detail || resData.message || "Sync error");
                }
            } catch (err) {
                self.writeLog(`CALENDAR SYNC ERROR: ${err.message}`, "err");
                soundSynth.playError();
            }
        });
    }

    // Listen to background sync updates from tool execution
    window.addEventListener('freja-calendar-updated', () => {
        self.loadGoogleCalendarDashboardUI();
    });

    // Insert new engram cards manually
    const btnAddMemoryManual = document.getElementById('btn-add-memory-manual');
    const inputNewMemory = document.getElementById('input-new-memory');

    if (btnAddMemoryManual && inputNewMemory) {
        btnAddMemoryManual.addEventListener('click', async () => {
            const text = inputNewMemory.value.trim();
            if (!text) return;
            soundSynth.playClick();
            inputNewMemory.value = "";
            self.writeLog("ENCODING MANUAL MEMORY ENGRAM", "sys");

            const success = await self.memory.addMemoryManual(text);
            if (success) {
                self.writeLog("MANUAL ENGRAM SECURED", "sys");
                soundSynth.playNotify();
                self.loadMemoryVaultUI();
            } else {
                self.writeLog("ENGRAM COGNITION FAILURE", "err");
                soundSynth.playError();
            }
        });

        inputNewMemory.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') btnAddMemoryManual.click();
        });
    }

    // Synchronize engrams list
    const btnRefreshMemory = document.getElementById('btn-refresh-memory');
    if (btnRefreshMemory) {
        btnRefreshMemory.addEventListener('click', () => {
            soundSynth.playClick();
            self.writeLog("SYNCHRONIZING NEURAL ENGRAMS", "sys");
            self.loadMemoryVaultUI();
        });
    }

    // Core Memory wipe-out button
    const btnWipeMemory = document.getElementById('btn-wipe-memory');
    if (btnWipeMemory) {
        btnWipeMemory.addEventListener('click', async () => {
            soundSynth.playError();
            if (confirm("IMPORTANT: Are you sure you want to delete all collected memories and engrams? This cannot be undone.")) {
                self.writeLog("INITIATING CORE MEMORY WIPE", "warn");
                const success = await self.memory.deleteAllMemories();
                if (success) {
                    self.writeLog("NEURAL PATHWAYS COMPLETELY CLEARED", "sys");
                    soundSynth.playStartupSweep();
                    self.loadMemoryVaultUI();
                } else {
                    self.writeLog("MEMORY CLEARANCE ABORTED OR FAILED", "err");
                }
            }
        });
    }

    // Local Speech Synthesizer voice selectors changes
    const selectVoice = document.getElementById('select-voice');
    if (selectVoice) {
        selectVoice.addEventListener('change', () => {
            self.speech.voiceIndex = selectVoice.value ? parseInt(selectVoice.value) : null;
        });
    }

    // ElevenLabs voice dropdown selection triggers
    const selectElevenVoice = document.getElementById('select-eleven-voice');
    const groupElevenCustom = document.getElementById('group-eleven-custom');
    if (selectElevenVoice && groupElevenCustom) {
        selectElevenVoice.addEventListener('change', () => {
            if (selectElevenVoice.value === 'custom') {
                groupElevenCustom.style.display = 'block';
            } else {
                groupElevenCustom.style.display = 'none';
            }
        });
    }

    // Sliders change bindings
    const sliderRate = document.getElementById('slider-rate');
    if (sliderRate) {
        sliderRate.addEventListener('input', () => {
            document.getElementById('val-rate').textContent = sliderRate.value;
            self.speech.rate = parseFloat(sliderRate.value);
        });
    }

    const sliderPitch = document.getElementById('slider-pitch');
    if (sliderPitch) {
        sliderPitch.addEventListener('input', () => {
            document.getElementById('val-pitch').textContent = sliderPitch.value;
            self.speech.pitch = parseFloat(sliderPitch.value);
        });
    }

    // Save settings form actions

    const btnSaveSettings = document.getElementById('btn-save-settings');
    btnSaveSettings.addEventListener('click', async () => {
        soundSynth.playClick();

        const inputAccessToken = document.getElementById('input-access-token');
        const accessTokenVal = inputAccessToken ? inputAccessToken.value.trim() : "";
        if (accessTokenVal && !accessTokenVal.startsWith("••••")) {
            localStorage.setItem("freja_access_token", accessTokenVal);
        }

        const sliderRate = document.getElementById('slider-rate');
        const sliderPitch = document.getElementById('slider-pitch');
        if (sliderRate) localStorage.setItem("freja_speech_rate", sliderRate.value);
        if (sliderPitch) localStorage.setItem("freja_speech_pitch", sliderPitch.value);

        const personaPresetSelect = document.getElementById('select-persona-preset');
        if (personaPresetSelect) {
            localStorage.setItem("freja_persona_preset", personaPresetSelect.value);
            const personaBadge = document.getElementById('active-persona-badge');
            if (personaBadge) {
                const config = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[personaPresetSelect.value] : null;
                personaBadge.textContent = config ? config.badge : personaPresetSelect.value.toUpperCase();
            }
        }

        const personaEl = document.getElementById('textarea-persona');
        if (personaEl) {
            localStorage.setItem("freja_speech_persona", personaEl.value);
            self.gemini.systemPrompt = personaEl.value;
        }

        const selectVoice = document.getElementById('select-voice');
        if (selectVoice && selectVoice.value) {
            localStorage.setItem("freja_speech_voiceidx", selectVoice.value);
        }

        const elevenVoiceEl = document.getElementById('select-eleven-voice');
        const elevenVoice = elevenVoiceEl ? elevenVoiceEl.value : "EXAVITQu4vr4xnSDxMaL";
        const elevenCustomVoiceEl = document.getElementById('input-eleven-custom-voice');
        const elevenCustomVoice = elevenCustomVoiceEl ? elevenCustomVoiceEl.value.trim() : "";

        localStorage.setItem("freja_eleven_voice", elevenVoice);
        self.speech.elevenVoice = elevenVoice;

        localStorage.setItem("freja_eleven_custom_voice", elevenCustomVoice);
        self.speech.elevenCustomVoice = elevenCustomVoice;

        // Collect all backend & integration keys (#key-*) and tool permission switches
        const backendPayload = {};
        document.querySelectorAll('[id^="key-"]').forEach(el => {
            const keyName = el.id.replace(/^key-/, '');
            if (keyName === 'freja_access_token') return;
            if (el.type === 'checkbox') {
                backendPayload[keyName] = el.checked ? 'true' : 'false';
            } else {
                const val = el.value.trim();
                if (!val.startsWith("••••")) {
                    backendPayload[keyName] = val;
                }
            }
        });

        document.querySelectorAll('#settings-tools-container input[type="checkbox"][data-permission-key]').forEach(chk => {
            const permKey = chk.getAttribute('data-permission-key');
            if (permKey) {
                const strVal = chk.checked ? 'true' : 'false';
                backendPayload[permKey] = strVal;
                localStorage.setItem(permKey, strVal);
            }
        });

        if (Object.keys(backendPayload).length > 0) {
            await self.saveKeysToServer(backendPayload);
            if (backendPayload.elevenlabs_api_key) {
                self.speech.elevenApiKey = "configured";
            }
            await self.loadKeysFromServer();
            if (typeof self.refreshBackendControlStatus === 'function') {
                self.refreshBackendControlStatus(true);
            }
        }

        self.writeLog("SYSTEM & INTERFACE CONFIGURATIONS SECURED", "sys");
        soundSynth.playNotify();

        const modalSettings = document.getElementById('modal-settings');
        if (modalSettings) modalSettings.classList.remove('active');
    });



    // Reset Settings button triggers
    const btnResetSettings = document.getElementById('btn-reset-settings');
    btnResetSettings.addEventListener('click', async () => {
        soundSynth.playError();
        if (confirm("Reset all settings to their defaults?")) {
            localStorage.clear();
            self.gemini.clearHistory();
            try {
                await fetch('/api/keys', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({
                        freja_gemini_apikey: "",
                        freja_eleven_apikey: "",
                        freja_mem0_apikey: ""
                    })
                });
                self.memory?.setServerConfigured?.(false);
            } catch (e) {
                console.error("Failed to reset keys on server:", e);
            }
            location.reload();
        }
    });


    // Open Accent Themes selector modal
    const btnThemeToggle = document.getElementById('btn-theme-toggle');
    const modalTheme = document.getElementById('modal-theme');
    const btnCloseTheme = document.getElementById('btn-close-theme');

    btnThemeToggle.addEventListener('click', () => {
        soundSynth.playClick();
        modalTheme.classList.add('active');
    });

    btnCloseTheme.addEventListener('click', () => {
        soundSynth.playClick();
        modalTheme.classList.remove('active');
    });

    // Selecting accent palettes cards
    const themeChoiceCards = document.querySelectorAll('.theme-choice-card');
    themeChoiceCards.forEach(card => {
        card.addEventListener('click', () => {
            soundSynth.playClick();
            themeChoiceCards.forEach(c => c.classList.remove('active'));
            card.classList.add('active');

            const selectedTheme = card.getAttribute('data-theme');
            self.applyTheme(selectedTheme);
            modalTheme.classList.remove('active');
            self.writeLog(`THEME SCHEME CONFIGURED: ${selectedTheme.toUpperCase()}`, "sys");
        });
    });

    // Light interface mode toggle handler
    const chkLightMode = document.getElementById('chk-light-mode');
    if (chkLightMode) {
        const isLight = localStorage.getItem("freja_light_mode") === "true";
        chkLightMode.checked = isLight;
        
        chkLightMode.addEventListener('change', (e) => {
            soundSynth.playClick();
            window.FrejaTheme.setLightMode(e.target.checked);
            self.writeLog(`LIGHT INTERFACE MODE: ${e.target.checked ? 'ENABLED' : 'DISABLED'}`, "sys");
        });
    }

    // Speech engine dynamic local voices lists filler callback
    this.speech.voiceUpdateCallback = (voices) => {
        selectVoice.innerHTML = '<option value="">Default voice (automatic)</option>';
        voices.forEach((voice, index) => {
            const option = document.createElement('option');
            option.value = index;
            option.textContent = `${voice.name} (${voice.lang})`;

            const savedVoiceIdx = localStorage.getItem("freja_speech_voiceidx");
            if (savedVoiceIdx && parseInt(savedVoiceIdx) === index) {
                option.selected = true;
                self.speech.voiceIndex = index;
            }

            selectVoice.appendChild(option);
        });
    };

    // Toggle Telegram Dashboard Modal
    const btnTelegram = document.getElementById('btn-telegram');
    const modalTelegram = document.getElementById('modal-telegram');
    const btnCloseTelegram = document.getElementById('btn-close-telegram');

    if (btnTelegram && modalTelegram && btnCloseTelegram) {
        btnTelegram.addEventListener('click', () => {
            soundSynth.playClick();
            modalTelegram.classList.add('active');
            self.loadTelegramDashboardUI();
        });

        btnCloseTelegram.addEventListener('click', () => {
            soundSynth.playClick();
            modalTelegram.classList.remove('active');
        });
    }


    const btnLearning = document.getElementById('btn-learning');
    const modalLearning = document.getElementById('modal-learning');
    const btnCloseLearning = document.getElementById('btn-close-learning');

    if (btnLearning && modalLearning && btnCloseLearning) {
        btnLearning.addEventListener('click', () => {
            soundSynth.playClick();
            modalLearning.classList.add('active');
            self.loadLearningVaultUI();
            self.loadCredentialsUI();
        });

        btnCloseLearning.addEventListener('click', () => {
            soundSynth.playClick();
            modalLearning.classList.remove('active');
        });
    }

    // Trigger manual learning process
    const btnStartLearning = document.getElementById('btn-start-learning');
    if (btnStartLearning) {
        btnStartLearning.addEventListener('click', async () => {
            const topicInput = document.getElementById('learning-input-topic');
            const topic = topicInput.value.trim();
            if (!topic) {
                alert("Enter a topic to learn about.");
                return;
            }

            soundSynth.playClick();
            btnStartLearning.disabled = true;
            topicInput.disabled = true;

            self.writeLog(`STARTING MANUAL LEARNING TASK FOR: "${topic}"`, "sys");

            try {
                const res = await fetch("/api/tools/execute", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ name: "learn_topic", args: { topic } })
                });
                if (res.ok) {
                    const data = await res.json();
                    if (data.task_id) {
                        self.pollLearningProgress(data.task_id);
                    }
                } else {
                    const err = await res.json();
                    self.writeLog(`LEARNING FAILURE: ${err.detail || "HTTP error"}`, "err");
                    soundSynth.playError();
                    btnStartLearning.disabled = false;
                    topicInput.disabled = false;
                }
            } catch (err) {
                console.error("Failed to start learning task:", err);
                btnStartLearning.disabled = false;
                topicInput.disabled = false;
            }
        });
    }

    // Cancel learning process
    const btnCancelLearning = document.getElementById('btn-cancel-learning');
    if (btnCancelLearning) {
        btnCancelLearning.addEventListener('click', async () => {
            soundSynth.playClick();
            try {
                const res = await fetch("/api/tools/cancel_download", { method: "POST" });
                if (res.ok) {
                    self.writeLog("LEARNING TASK CANCELLED BY USER", "warn");
                }
            } catch (err) {
                console.error("Failed to cancel learning:", err);
            }
        });
    }

    // Save domain credentials
    const btnSaveCredentials = document.getElementById('btn-save-credentials');
    if (btnSaveCredentials) {
        btnSaveCredentials.addEventListener('click', async () => {
            const domainInput = document.getElementById('cred-input-domain');
            const userInput = document.getElementById('cred-input-user');
            const passInput = document.getElementById('cred-input-pass');

            const domain = domainInput.value.trim();
            const username = userInput.value.trim();
            const password = passInput.value.trim();

            if (!domain || !username || !password) {
                alert("Fill in the domain, username and password.");
                return;
            }

            soundSynth.playClick();
            btnSaveCredentials.disabled = true;

            try {
                const res = await fetch("/api/learning/credentials", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ domain, username, password })
                });
                if (res.ok) {
                    self.writeLog(`CREDENTIALS SAVED FOR: ${domain}`, "sys");
                    domainInput.value = "";
                    userInput.value = "";
                    passInput.value = "";
                    self.loadCredentialsUI();
                } else {
                    const err = await res.json();
                    alert("Could not save the credentials: " + (err.detail || "Error"));
                }
            } catch (err) {
                console.error(err);
            } finally {
                btnSaveCredentials.disabled = false;
            }
        });
    }

    // Refresh learning vault & credentials
    const btnRefreshLearning = document.getElementById('btn-refresh-learning');
    if (btnRefreshLearning) {
        btnRefreshLearning.addEventListener('click', () => {
            soundSynth.playClick();
            self.loadLearningVaultUI();
            self.loadCredentialsUI();
        });
    }


    const btnSaveTelegram = document.getElementById('btn-save-telegram');
    if (btnSaveTelegram) {
        btnSaveTelegram.addEventListener('click', async () => {
            soundSynth.playClick();
            const token = document.getElementById('telegram-input-token').value.trim();
            const chatId = document.getElementById('telegram-input-chat-id').value.trim();

            self.writeLog("SAVING TELEGRAM CONFIGURATIONS...", "sys");
            try {
                const res = await fetch('/api/telegram/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token: token, chat_id: chatId })
                });
                const resData = await res.json();
                if (res.ok && resData.status === 'success') {
                    self.writeLog("TELEGRAM CONFIGURATIONS SECURED SUCCESS", "sys");
                    soundSynth.playNotify();
                    self.loadTelegramDashboardUI();
                } else {
                    throw new Error(resData.detail || "Save error");
                }
            } catch (err) {
                self.writeLog(`TELEGRAM SAVE ERROR: ${err.message}`, "err");
                soundSynth.playError();
                alert("Could not save the settings: " + err.message);
            }
        });
    }

    const btnRefreshTelegram = document.getElementById('btn-refresh-telegram');
    if (btnRefreshTelegram) {
        btnRefreshTelegram.addEventListener('click', () => {
            soundSynth.playClick();
            self.loadTelegramDashboardUI();
        });
    }

    // The PT panel's own chat box was removed - its wiring lived here. Training questions
    // go to the main chat, which now has the live program in its system prompt.
};

FrejaUIController.prototype.pollClientRestart = async function() {
    // Reload only once a NEW server process answers: the old one keeps answering for a moment
    // after the update response, so a plain "is it up?" poll reloaded too early (#46, #60).
    const self = this;
    const readBootId = async () => {
        const res = await fetch('/api/system/boot-id', { cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()).boot_id;
    };
    let oldBootId = null;
    try { oldBootId = await readBootId(); } catch (e) { /* already going down */ }

    let attempts = 0;
    const MAX_ATTEMPTS = 60; // ~90 s
    const interval = setInterval(async () => {
        attempts++;
        try {
            const bootId = await readBootId();
            if (bootId && bootId !== oldBootId) {
                clearInterval(interval);
                self.writeLog("SERVER RESTARTED. RELOADING THE CLIENT...", "sys");
                setTimeout(() => location.reload(), 1000);
                return;
            }
        } catch (e) {
            // Server down or answering 5xx while restarting - keep polling until the cap.
        }
        if (attempts >= MAX_ATTEMPTS) {
            clearInterval(interval);
            self.writeLog("COULD NOT CONFIRM THE RESTART AUTOMATICALLY. RELOAD MANUALLY.", "warn");
            alert("Could not confirm the restart automatically. Please reload the page manually.");
        }
    }, 1500);
};
