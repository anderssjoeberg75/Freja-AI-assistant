/**
 * F.R.E.J.A. UI Controller - Event Bindings Module
 */
FrejaUIController.prototype.bindEvents = function () {
    if (this._eventsBound) return;
    this._eventsBound = true;

    const self = this;

    const shield = document.getElementById('interaction-shield');
    const initAudioBtn = document.getElementById('btn-initialize-audio');

    const removeShield = () => {
        try {
            soundSynth.init();
            soundSynth.playStartupSweep();
        } catch (e) {
            console.warn("[AUDIO] Sound synth init error:", e);
        }

        if (shield) {
            shield.classList.add('fade-out');
            shield.style.pointerEvents = 'none';
            setTimeout(() => { shield.style.display = 'none'; }, 500);
        }

        self.writeLog("COGNITIVE SERVICES LINKING ACTIVE", "sys");
        self.writeLog("SPEECH RECOGNITION ONLINE [SV-SE]", "sys");

        // Populate camera selection inputs dropdown
        try {
            self.loadCameraDevices();
        } catch (e) {
            console.warn("[CAMERA] Device load warning:", e);
        }

        // Initiate Humanoid 3D Visualizer (Replaces the 2D avatar in the center HUD)
        try {
            if (typeof FrejaHumanoidEngine !== 'undefined') {
                window.humanoidEngine = new FrejaHumanoidEngine('humanoid-webgl-mount');
                window.visualizer = window.humanoidEngine;
                window.visualizer.setThemeHue(self.getCurrentThemeHue());
            } else if (typeof ArcReactorVisualizer !== 'undefined') {
                window.visualizer = new ArcReactorVisualizer('arc-canvas');
                window.visualizer.setThemeHue(self.getCurrentThemeHue());
                window.visualizer.startAnimation();
            }
        } catch (e) {
            console.warn("[HUMANOID] Engine init warning:", e);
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

    if (initAudioBtn) {
        initAudioBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            removeShield();
        });
    }
    if (shield) {
        shield.addEventListener('click', (e) => {
            removeShield();
        });
    }

    // Auto-start client interface directly on page load
    removeShield();

    // Voice Microphone Activation Toggle Button
    const btnMic = document.getElementById('btn-mic');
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
        self.writeLog(`HEARD: "${text}"`, "user");
        self.appendChatMessage("user", text, true);
        self.processUserQuery(text);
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
        self.processUserQuery(query);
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
            self.loadCameraDevices();
        });
        selectCamera.addEventListener('change', () => {
            const val = selectCamera.value;
            self.startCameraStream(val);
            localStorage.setItem("freja_camera_device_id", val);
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

    // Test Voice button click trigger
    const btnTestVoice = document.getElementById('btn-test-voice');
    if (btnTestVoice) {
        btnTestVoice.addEventListener('click', () => {
            soundSynth.playClick();
            const sv = self.speech.lang === 'sv-SE';
            const testMsg = sv
                ? "Detta är en testsekvens för Frejas röstgränssnitt."
                : "This is a diagnostic vocal sequence for Freya.";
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
    });

    btnCloseSettings.addEventListener('click', () => {
        soundSynth.playClick();
        modalSettings.classList.remove('active');
    });

    // User Auth Modal Event Handlers
    const btnUserAuth = document.getElementById('btn-user-auth');
    const modalUserAuth = document.getElementById('modal-user-auth');
    const btnCloseAuth = document.getElementById('btn-close-auth');
    const btnAuthModeToggle = document.getElementById('btn-auth-mode-toggle');
    const btnAuthSubmit = document.getElementById('btn-auth-submit');
    const inputAuthEmail = document.getElementById('input-auth-email');
    const inputAuthPassword = document.getElementById('input-auth-password');
    const inputAuthName = document.getElementById('input-auth-name');
    const groupAuthName = document.getElementById('group-auth-name');
    const authStatusBanner = document.getElementById('auth-status-banner');
    const authErrorMsg = document.getElementById('auth-error-msg');

    let isRegisterMode = false;

    function updateAuthStatusDisplay() {
        const token = localStorage.getItem("freja_jwt_token");
        const userEmail = localStorage.getItem("freja_user_email");
        if (token && userEmail) {
            if (authStatusBanner) {
                authStatusBanner.innerHTML = `<i class="fa-solid fa-circle-check" style="color: #30d158; margin-right: 6px;"></i> Inloggad som: <strong>${userEmail}</strong>`;
            }
            if (btnAuthSubmit) btnAuthSubmit.textContent = "LOGGA UT";
        } else {
            if (authStatusBanner) {
                authStatusBanner.innerHTML = `<i class="fa-solid fa-circle-info" style="margin-right: 6px;"></i> Standardläge (Enskild användare / Admin)`;
            }
            if (btnAuthSubmit) btnAuthSubmit.textContent = isRegisterMode ? "SKAPA KONTO" : "LOGGA IN";
        }
    }

    if (btnUserAuth && modalUserAuth) {
        btnUserAuth.addEventListener('click', () => {
            soundSynth.playClick();
            updateAuthStatusDisplay();
            modalUserAuth.classList.add('active');
        });
    }

    if (btnCloseAuth && modalUserAuth) {
        btnCloseAuth.addEventListener('click', () => {
            soundSynth.playClick();
            modalUserAuth.classList.remove('active');
        });
    }

    if (btnAuthModeToggle) {
        btnAuthModeToggle.addEventListener('click', () => {
            soundSynth.playClick();
            isRegisterMode = !isRegisterMode;
            if (groupAuthName) groupAuthName.style.display = isRegisterMode ? 'flex' : 'none';
            btnAuthModeToggle.textContent = isRegisterMode ? "Redan konto? Logga in" : "Skapa nytt konto";
            updateAuthStatusDisplay();
        });
    }

    if (btnAuthSubmit) {
        btnAuthSubmit.addEventListener('click', async () => {
            soundSynth.playClick();
            if (authErrorMsg) authErrorMsg.style.display = 'none';

            // If already logged in, clicking the button logs out
            if (localStorage.getItem("freja_jwt_token")) {
                localStorage.removeItem("freja_jwt_token");
                localStorage.removeItem("freja_user_email");
                updateAuthStatusDisplay();
                alert("Du har loggats ut.");
                return;
            }

            const email = inputAuthEmail ? inputAuthEmail.value.trim() : '';
            const password = inputAuthPassword ? inputAuthPassword.value.trim() : '';
            const name = inputAuthName ? inputAuthName.value.trim() : '';

            if (!email || !password) {
                if (authErrorMsg) {
                    authErrorMsg.textContent = "Ange både e-post och lösenord.";
                    authErrorMsg.style.display = 'block';
                }
                return;
            }

            const endpoint = isRegisterMode ? '/api/auth/register' : '/api/auth/login';
            const payload = isRegisterMode ? { email, password, name } : { email, password };

            try {
                const res = await fetch(endpoint, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || "Autentisering misslyckades");
                }

                localStorage.setItem("freja_jwt_token", data.access_token);
                localStorage.setItem("freja_user_email", data.email);
                updateAuthStatusDisplay();
                if (modalUserAuth) modalUserAuth.classList.remove('active');
                alert(`Välkommen! Inloggad som ${data.email}`);
                location.reload();
            } catch (err) {
                if (authErrorMsg) {
                    authErrorMsg.textContent = err.message;
                    authErrorMsg.style.display = 'block';
                }
            }
        });
    }

    // Toggle Access Token visibility mask
    const btnToggleAccessToken = document.getElementById('btn-toggle-access-token');
    const inputAccessTokenField = document.getElementById('input-access-token');
    if (btnToggleAccessToken && inputAccessTokenField) {
        btnToggleAccessToken.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputAccessTokenField.type === 'password') {
                inputAccessTokenField.type = 'text';
                btnToggleAccessToken.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputAccessTokenField.type = 'password';
                btnToggleAccessToken.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

    // Login Submit action for auth overlay
    const btnSubmitLogin = document.getElementById('btn-submit-login');
    const inputLoginToken = document.getElementById('input-login-token');
    const loginErrorMsg = document.getElementById('login-error-msg');
    const modalAuthLogin = document.getElementById('modal-auth-login');
    if (btnSubmitLogin && inputLoginToken && modalAuthLogin) {
        btnSubmitLogin.addEventListener('click', async () => {
            soundSynth.playClick();
            const token = inputLoginToken.value.trim();
            if (!token) return;

            // Test connection with token
            localStorage.setItem('freja_access_token', token);
            try {
                const res = await window.originalFetch('/api/keys', {
                    headers: { 'X-Freja-Token': token }
                });
                if (res.ok) {
                    modalAuthLogin.classList.remove('active');
                    if (loginErrorMsg) loginErrorMsg.style.display = 'none';
                    self.writeLog("ACCESS TOKEN GRANTED. SESSION RE-ESTABLISHED.", "sys");
                    soundSynth.playNotify();
                    // Reload keys
                    await self.loadKeysFromServer();
                    self.initializeUI();
                } else {
                    localStorage.removeItem('freja_access_token');
                    if (loginErrorMsg) loginErrorMsg.style.display = 'block';
                    soundSynth.playError();
                }
            } catch (err) {
                localStorage.removeItem('freja_access_token');
                if (loginErrorMsg) loginErrorMsg.style.display = 'block';
                soundSynth.playError();
            }
        });
    }

    // Toggle Login Token visibility mask
    const btnToggleLoginToken = document.getElementById('btn-toggle-login-token');
    if (btnToggleLoginToken && inputLoginToken) {
        btnToggleLoginToken.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputLoginToken.type === 'password') {
                inputLoginToken.type = 'text';
                btnToggleLoginToken.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputLoginToken.type = 'password';
                btnToggleLoginToken.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

    // Toggle API Keys visibility masks
    const btnToggleKey = document.getElementById('btn-toggle-key');
    const inputApiKey = document.getElementById('input-api-key');
    if (btnToggleKey && inputApiKey) {
        btnToggleKey.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputApiKey.type === 'password') {
                inputApiKey.type = 'text';
                btnToggleKey.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputApiKey.type = 'password';
                btnToggleKey.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

    const btnToggleElevenKey = document.getElementById('btn-toggle-eleven-key');
    const inputElevenKey = document.getElementById('input-eleven-key');
    if (btnToggleElevenKey && inputElevenKey) {
        btnToggleElevenKey.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputElevenKey.type === 'password') {
                inputElevenKey.type = 'text';
                btnToggleElevenKey.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputElevenKey.type = 'password';
                btnToggleElevenKey.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

    const btnToggleMem0Key = document.getElementById('btn-toggle-mem0-key');
    const inputMem0Key = document.getElementById('input-mem0-key');
    if (btnToggleMem0Key && inputMem0Key) {
        btnToggleMem0Key.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputMem0Key.type === 'password') {
                inputMem0Key.type = 'text';
                btnToggleMem0Key.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputMem0Key.type = 'password';
                btnToggleMem0Key.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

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

            // Save keys to secure SQLite database
            await self.saveKeysToServer({
                freja_mem0_apikey: mem0Key
            });

            self.writeLog("NEURAL MEMORY CONFIGURATION SECURED", "sys");
            soundSynth.playNotify();
        });
    }

    // Toggle Google Calendar API config password visibility
    const btnToggleGoogleSecret = document.getElementById('btn-toggle-google-calendar-secret');
    const inputGoogleSecret = document.getElementById('input-google-calendar-client-secret');
    if (btnToggleGoogleSecret && inputGoogleSecret) {
        btnToggleGoogleSecret.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputGoogleSecret.type === 'password') {
                inputGoogleSecret.type = 'text';
                btnToggleGoogleSecret.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputGoogleSecret.type = 'password';
                btnToggleGoogleSecret.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

    const btnToggleGoogleToken = document.getElementById('btn-toggle-google-calendar-token');
    const inputGoogleToken = document.getElementById('input-google-calendar-refresh-token');
    if (btnToggleGoogleToken && inputGoogleToken) {
        btnToggleGoogleToken.addEventListener('click', () => {
            soundSynth.playClick();
            if (inputGoogleToken.type === 'password') {
                inputGoogleToken.type = 'text';
                btnToggleGoogleToken.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
            } else {
                inputGoogleToken.type = 'password';
                btnToggleGoogleToken.innerHTML = '<i class="fa-solid fa-eye"></i>';
            }
        });
    }

    // Save Google Calendar API settings from Google Calendar modal
    const btnSaveGoogleCalendarApi = document.getElementById('btn-save-google-calendar-api');
    if (btnSaveGoogleCalendarApi) {
        btnSaveGoogleCalendarApi.addEventListener('click', async () => {
            soundSynth.playClick();

            const googleClientId = document.getElementById('input-google-calendar-client-id').value.trim();
            const googleClientSecret = document.getElementById('input-google-calendar-client-secret').value;
            const googleRefreshToken = document.getElementById('input-google-calendar-refresh-token').value;

            localStorage.setItem("freja_google_calendar_client_id", googleClientId);
            localStorage.setItem("freja_google_calendar_client_secret", googleClientSecret);
            localStorage.setItem("freja_google_calendar_refresh_token", googleRefreshToken);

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

        const inputBackendUrl = document.getElementById('input-backend-url');
        let backendUrlVal = inputBackendUrl ? inputBackendUrl.value.trim() : "";
        if (backendUrlVal) {
            if (!backendUrlVal.startsWith('http://') && !backendUrlVal.startsWith('https://') && !backendUrlVal.startsWith('//')) {
                backendUrlVal = window.location.protocol + '//' + backendUrlVal;
            }
            localStorage.setItem("freja_backend_url", backendUrlVal);
            if (inputBackendUrl) inputBackendUrl.value = backendUrlVal;
        }

        const inputAccessToken = document.getElementById('input-access-token');
        const accessTokenVal = inputAccessToken ? inputAccessToken.value.trim() : "";
        if (accessTokenVal) {
            localStorage.setItem("freja_access_token", accessTokenVal);
        }

        const sliderRate = document.getElementById('slider-rate');
        const sliderPitch = document.getElementById('slider-pitch');
        if (sliderRate) localStorage.setItem("freja_speech_rate", sliderRate.value);
        if (sliderPitch) localStorage.setItem("freja_speech_pitch", sliderPitch.value);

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
        const elevenVoice = elevenVoiceEl ? elevenVoiceEl.value : "21m00Tcm4TlvDq8ikWAM";
        const elevenCustomVoiceEl = document.getElementById('input-eleven-custom-voice');
        const elevenCustomVoice = elevenCustomVoiceEl ? elevenCustomVoiceEl.value.trim() : "";

        localStorage.setItem("freja_eleven_voice", elevenVoice);
        self.speech.elevenVoice = elevenVoice;

        localStorage.setItem("freja_eleven_custom_voice", elevenCustomVoice);
        self.speech.elevenCustomVoice = elevenCustomVoice;

        // Save access token to secure SQLite database if provided
        if (accessTokenVal) {
            try {
                await self.saveKeysToServer({ freja_access_token: accessTokenVal });
            } catch (e) {
                console.error("Failed to save token to server:", e);
            }
        }

        self.writeLog("INTERFACE CONFIGURATIONS SECURED & SAVED", "sys");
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
        const isLight = localStorage.getItem("freja_light_mode") !== "false";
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

    // =========================================================================
    // HUMANOID AVATAR MODE CONTROLS (REZNIKOV / APEX ARCHITECTURE)
    // =========================================================================
    const btnHumanoidMode = document.getElementById('btn-humanoid-mode');
    const humanoidOverlay = document.getElementById('humanoid-overlay');
    const btnHumanoidExit = document.getElementById('btn-humanoid-exit');
    const btnHumanoidReplay = document.getElementById('btn-humanoid-replay');
    const btnHumanoidSkip = document.getElementById('btn-humanoid-skip');
    const btnHumanoidCamTrack = document.getElementById('btn-humanoid-cam-track');
    const lblHumanoidCam = document.getElementById('lbl-humanoid-cam');
    const btnHumanoidFx = document.getElementById('btn-humanoid-fx');
    const lblHumanoidFx = document.getElementById('lbl-humanoid-fx');
    const btnHumanoidTechToggle = document.getElementById('btn-humanoid-tech-toggle');
    const btnCloseTechPanel = document.getElementById('btn-close-tech-panel');
    const humanoidTechPanel = document.getElementById('humanoid-tech-panel');
    const moodButtons = document.querySelectorAll('.btn-mood-preview');
    const btnHumanoidMic = document.getElementById('btn-humanoid-mic');
    const humanoidTextInput = document.getElementById('humanoid-text-input');
    const btnHumanoidSend = document.getElementById('btn-humanoid-send');

    const ensureHumanoidEngine = () => {
        if (!window.humanoidEngine && typeof FrejaHumanoidEngine !== 'undefined') {
            window.humanoidEngine = new FrejaHumanoidEngine('humanoid-webgl-mount');
            window.visualizer = window.humanoidEngine;
        }
    };

    const arcContainer = document.getElementById('arc-container');
    if (arcContainer && btnHumanoidMode) {
        arcContainer.addEventListener('click', () => {
            btnHumanoidMode.click();
        });
    }

    if (btnHumanoidMode && humanoidOverlay) {
        btnHumanoidMode.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            humanoidOverlay.classList.remove('hidden');
            ensureHumanoidEngine();
            if (window.humanoidEngine) {
                window.humanoidEngine.setContainer('humanoid-canvas-container');
            }
            self.writeLog("ENGAGING FULL-SCREEN HUMANOID MODE (APEX PROTOCOL)", "sys");
        });
    }

    if (btnHumanoidExit && humanoidOverlay) {
        btnHumanoidExit.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            humanoidOverlay.classList.add('hidden');
            if (window.humanoidEngine) {
                window.humanoidEngine.setContainer('humanoid-webgl-mount');
            }
            self.writeLog("RETURNING TO MAIN HUD", "sys");
        });
    }

    if (btnHumanoidReplay) {
        btnHumanoidReplay.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            ensureHumanoidEngine();
            if (window.humanoidEngine) window.humanoidEngine.replayAssembly();
        });
    }

    if (btnHumanoidSkip) {
        btnHumanoidSkip.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            ensureHumanoidEngine();
            if (window.humanoidEngine) window.humanoidEngine.skipAssembly();
        });
    }

    // Camera Tracking Toggle
    if (btnHumanoidCamTrack && lblHumanoidCam) {
        let camActive = false;
        btnHumanoidCamTrack.addEventListener('click', async () => {
            if (window.soundSynth) soundSynth.playClick();
            camActive = !camActive;
            lblHumanoidCam.textContent = camActive ? "ON" : "OFF";
            btnHumanoidCamTrack.classList.toggle('active', camActive);
            ensureHumanoidEngine();
            if (window.humanoidEngine) {
                window.humanoidEngine.setTrackingMode(camActive ? 'camera' : 'mouse');
            }
            if (camActive && window.FrejaCamera) {
                if (!window.FrejaCamera.cameraStream) {
                    window.FrejaCamera.loadCameraDevices();
                }
            }
        });
    }

    // FX Cycle: High -> Eco -> Off -> High
    if (btnHumanoidFx && lblHumanoidFx) {
        const modes = ['high', 'eco', 'off'];
        let curIdx = 0;
        btnHumanoidFx.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            curIdx = (curIdx + 1) % modes.length;
            const newMode = modes[curIdx];
            lblHumanoidFx.textContent = newMode.toUpperCase();
            ensureHumanoidEngine();
            if (window.humanoidEngine) window.humanoidEngine.setFxMode(newMode);
        });
    }

    // Technical Diagnostics Panel Toggle
    if (btnHumanoidTechToggle && humanoidTechPanel) {
        btnHumanoidTechToggle.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            humanoidTechPanel.classList.toggle('collapsed');
        });
    }
    if (btnCloseTechPanel && humanoidTechPanel) {
        btnCloseTechPanel.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            humanoidTechPanel.classList.add('collapsed');
        });
    }

    // Mood preview buttons (Idle, Listening, Thinking, Speaking)
    moodButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            if (window.soundSynth) soundSynth.playClick();
            const mood = btn.dataset.mood;
            moodButtons.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            ensureHumanoidEngine();
            if (window.humanoidEngine) window.humanoidEngine.setMood(mood);
            if (window.visualizer) {
                const reverseMap = {
                    'IDLE': 'SLEEPING',
                    'LISTENING': 'LISTENING',
                    'THINKING': 'PROCESSING',
                    'SPEAKING': 'SPEAKING'
                };
                window.visualizer.state = reverseMap[mood] || 'SLEEPING';
            }
        });
    });

    // Voice microphone in Humanoid mode
    if (btnHumanoidMic) {
        btnHumanoidMic.addEventListener('click', () => {
            const mainMic = document.getElementById('btn-mic');
            if (mainMic) mainMic.click();
            btnHumanoidMic.classList.toggle('active', self.speech && self.speech.isListening);
        });
    }

    // Text query in Humanoid mode
    const handleHumanoidSend = () => {
        if (!humanoidTextInput) return;
        const text = humanoidTextInput.value.trim();
        if (!text) return;
        humanoidTextInput.value = '';
        if (window.soundSynth) soundSynth.playClick();
        self.appendChatMessage("user", text, true);
        self.processUserQuery(text);
    };

    if (btnHumanoidSend) {
        btnHumanoidSend.addEventListener('click', handleHumanoidSend);
    }
    if (humanoidTextInput) {
        humanoidTextInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') handleHumanoidSend();
        });
    }
};

FrejaUIController.prototype.pollClientRestart = function() {
    let attempts = 0;
    const self = this;
    const interval = setInterval(async () => {
        attempts++;
        try {
            const token = localStorage.getItem('freja_access_token') || "";
            const headers = {};
            if (token) headers['X-Freja-Token'] = token;

            const res = await fetch('/api/keys', { headers: headers });
            if (res.ok || res.status === 401) {
                clearInterval(interval);
                self.writeLog("SERVERN OMSTARTAD. LADDAR OM KLIENTEN...", "sys");
                setTimeout(() => location.reload(), 1000);
            }
        } catch (e) {
            if (attempts > 35) {
                clearInterval(interval);
                self.writeLog("KUNDE INTE BEKRÄFTA OMSTART AUTOMATISKT. LADDA OM MANUELLT.", "warn");
                alert("Kunde inte bekräfta omstart automatiskt. Ladda om sidan manuellt.");
            }
        }
    }, 1500);
};
