/**
 * F.R.E.J.A. UI Controller - UI Initialization Module
 */



FrejaUIController.prototype.initializeUI = function() {
    // No baked-in fallback token (see app.js): empty until boot mirrors it from /api/keys.
    const accessToken = localStorage.getItem("freja_access_token") || "";
    const inputAccessToken = document.getElementById('input-access-token');
    if (inputAccessToken) inputAccessToken.value = accessToken;

    localStorage.removeItem("freja_backend_url");

    // Immediate memory purge requested by user: reset local memories clean
    const MEMORY_WIPE_VERSION = "2026-11-21-wipe-v1";
    if (localStorage.getItem("freja_memory_wipe_version") !== MEMORY_WIPE_VERSION) {
        localStorage.removeItem("freja_local_memories");
        localStorage.removeItem("freja_custom_personas");
        localStorage.setItem("freja_memory_wipe_version", MEMORY_WIPE_VERSION);
    }

    // Load voice speech rates
    const rate = localStorage.getItem("freja_speech_rate") || "1.0";
    const pitch = localStorage.getItem("freja_speech_pitch") || "1.0";
    // Modular personality presets (loaded from client/js/personas/*.js)
    const PERSONA_PRESETS = window.FREJA_PERSONA_PRESETS || {
        tars: "You are FREJA (F.R.E.J.A.), Anders' witty, sarcastic and razor-sharp personal AI assistant, styled with the humor of T.A.R.S. (humor setting: 85%) and the sophisticated, loyal British charm of J.A.R.V.I.S. from Iron Man. Keep responses strictly concise and punchy (max 2 to 3 short sentences, ~30 words). You must ALWAYS answer and speak directly in English, without internal monologue or thinking out loud.",
        mentor: "You are FREJA (F.R.E.J.A.), Anders' warm, empathetic and deeply caring mentor and life coach. You listen attentively, encourage him, and provide calm, constructive guidance.",
        classic: "You are FREJA (F.R.E.J.A.), an extremely intelligent, polite and witty personal AI assistant created specifically for Anders. Answer concisely without internal monologue."
    };
    window.FREJA_PERSONA_PRESETS = PERSONA_PRESETS;

    const personaPresetSelect = document.getElementById('select-persona-preset');
    const personaBadge = document.getElementById('active-persona-badge');
    const personaEl = document.getElementById('textarea-persona');

    const PERSONA_VERSION = "2026-11-21-v24-shared-reply-language";
    const lastPersonaVersion = localStorage.getItem("freja_persona_version");

    let currentPreset = localStorage.getItem("freja_persona_preset") || "tars";
    if (lastPersonaVersion !== PERSONA_VERSION || currentPreset === "gunilla" || (window.FREJA_PERSONAS && !window.FREJA_PERSONAS[currentPreset])) {
        currentPreset = "tars";
        localStorage.setItem("freja_persona_preset", "tars");
    }
    const currentPersonaConfig = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[currentPreset] : null;
    let persona = (currentPersonaConfig && currentPersonaConfig.prompt) || PERSONA_PRESETS[currentPreset] || PERSONA_PRESETS.tars;

    // Cache-bust stale persona prompts if definitions updated or version bumped
    if (lastPersonaVersion !== PERSONA_VERSION || !localStorage.getItem("freja_speech_persona")) {
        if (currentPreset && (currentPersonaConfig?.prompt || PERSONA_PRESETS[currentPreset])) {
            persona = currentPersonaConfig?.prompt || PERSONA_PRESETS[currentPreset];
            localStorage.setItem("freja_speech_persona", persona);
        }
        localStorage.setItem("freja_persona_version", PERSONA_VERSION);
    }

    if (personaPresetSelect) {
        personaPresetSelect.value = currentPreset;
    }
    if (personaBadge) {
        const config = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[currentPreset] : null;
        personaBadge.textContent = config ? config.badge : (currentPreset === 'tars' ? 'T.A.R.S.' : (currentPreset === 'mentor' ? 'MENTOR' : currentPreset.toUpperCase()));
    }
    if (personaEl) {
        personaEl.value = persona;
    }
    this.gemini.systemPrompt = persona;
    const autospeak = localStorage.getItem("freja_autospeak") !== "false";
    const lang = localStorage.getItem("freja_lang") || "en-US";
    const theme = localStorage.getItem("freja_theme") || "cyan";

    const sliderRate = document.getElementById('slider-rate');
    const valRate = document.getElementById('val-rate');
    if (sliderRate) sliderRate.value = rate;
    if (valRate) valRate.textContent = rate;
    this.speech.rate = parseFloat(rate);

    const sliderPitch = document.getElementById('slider-pitch');
    const valPitch = document.getElementById('val-pitch');
    if (sliderPitch) sliderPitch.value = pitch;
    if (valPitch) valPitch.textContent = pitch;

    if (personaEl) personaEl.value = persona;
    this.gemini.systemPrompt = persona;
    if (this.gemini && typeof this.gemini.loadApiKey === 'function') {
        this.gemini.loadApiKey();
    }



    const chkAutospeak = document.getElementById('chk-autospeak');
    if (chkAutospeak) chkAutospeak.checked = autospeak;
    this.speech.autoSpeak = autospeak;

    const selectLangQuick = document.getElementById('select-lang-quick');
    if (selectLangQuick) selectLangQuick.value = lang;
    this.speech.setLanguage(lang);

    // Load ElevenLabs API keys & voice configs
    let elevenKey = localStorage.getItem("freja_eleven_apikey") || "";
    if (elevenKey === "e4984cf824dd4f39f489d3dd4ed6f22518700d4ad0f9a8077a7915a85b23b81d") {
        elevenKey = "";
        localStorage.removeItem("freja_eleven_apikey");
    }
    let elevenVoice = localStorage.getItem("freja_eleven_voice");
    if (!elevenVoice || elevenVoice === "21m00Tcm4TlvDq8ikWAM" || elevenVoice === "EXAVITQu4vr4xnSDxMaL" || elevenVoice === "aSLKtNoVBZlxQEMsnGL2" || elevenVoice.includes("Gunilla") || elevenVoice === "voicestudio:alloy") {
        elevenVoice = "voicestudio:Jarvis";
        localStorage.setItem("freja_eleven_voice", elevenVoice);
    }
    const elevenCustomVoice = localStorage.getItem("freja_eleven_custom_voice") || "";

    const inputElevenKey = document.getElementById('input-eleven-key');
    if (inputElevenKey) inputElevenKey.value = elevenKey;
    if (elevenKey) {
        this.speech.elevenApiKey = elevenKey;
    }

    if (currentPersonaConfig && currentPersonaConfig.voiceId) {
        if (currentPersonaConfig.voiceEngine === 'edge' || !currentPersonaConfig.voiceEngine) {
            elevenVoice = currentPersonaConfig.voiceId.startsWith('edge:') ? currentPersonaConfig.voiceId : ("edge:" + currentPersonaConfig.voiceId);
        } else if (currentPersonaConfig.voiceEngine === 'voicestudio') {
            elevenVoice = currentPersonaConfig.voiceId.startsWith('voicestudio:') ? currentPersonaConfig.voiceId : ("voicestudio:" + currentPersonaConfig.voiceId);
        } else {
            elevenVoice = currentPersonaConfig.voiceId;
        }
    }

    const selectElevenVoice = document.getElementById('select-eleven-voice');
    if (selectElevenVoice) selectElevenVoice.value = elevenVoice;
    this.speech.elevenVoice = elevenVoice;

    const inputElevenCustom = document.getElementById('input-eleven-custom-voice');
    if (inputElevenCustom) inputElevenCustom.value = elevenCustomVoice;
    this.speech.elevenCustomVoice = elevenCustomVoice;

    // Toggle custom ElevenLabs voice input group dynamically
    const groupElevenCustom = document.getElementById('group-eleven-custom');
    if (groupElevenCustom) {
        groupElevenCustom.style.display = (elevenVoice === 'custom') ? 'block' : 'none';
    }

    // Load Mem0 credentials
    const mem0Key = localStorage.getItem("freja_mem0_apikey") || "";
    const mem0Enabled = localStorage.getItem("freja_mem0_enabled") !== "false";
    
    const inputMem0Key = document.getElementById('input-mem0-key');
    if (inputMem0Key) inputMem0Key.value = mem0Key;
    const chkUseMem0 = document.getElementById('chk-use-mem0');
    if (chkUseMem0) chkUseMem0.checked = mem0Enabled;
    
    window.syncKeysFromServer = async function() {
        try {
            const token = localStorage.getItem('freja_access_token') || "";
            const headers = {};
            if (token) headers['X-Freja-Token'] = token;
            const res = await fetch('/api/keys?unmask=true', { headers });
            if (res.ok) {
                const keys = await res.json();
                // Secrets only go into the (admin-only) settings inputs, never into
                // localStorage, where any script on the origin could read them (#37). app.js
                // purges them from localStorage on load for the same reason.
                const setKey = (id, keyName, persist) => {
                    if (keys[keyName]) {
                        if (persist) localStorage.setItem(keyName, keys[keyName]);
                        const input = document.getElementById(id);
                        if (input) input.value = keys[keyName];
                    }
                };
                setKey('input-google-calendar-client-id', 'freja_google_calendar_client_id', true);
                setKey('input-google-calendar-client-secret', 'freja_google_calendar_client_secret', false);
                setKey('input-google-calendar-refresh-token', 'freja_google_calendar_refresh_token', false);
                localStorage.removeItem('freja_google_calendar_client_secret');
                localStorage.removeItem('freja_google_calendar_refresh_token');
            }
        } catch(e) {
            console.warn("Could not sync keys from server:", e);
        }
    };
    window.syncKeysFromServer();

    const googleClientId = localStorage.getItem("freja_google_calendar_client_id") || "";
    const googleClientSecret = localStorage.getItem("freja_google_calendar_client_secret") || "";
    const googleRefreshToken = localStorage.getItem("freja_google_calendar_refresh_token") || "";
    const inputGoogleClientId = document.getElementById('input-google-calendar-client-id');
    if (inputGoogleClientId) inputGoogleClientId.value = googleClientId;
    const inputGoogleClientSecret = document.getElementById('input-google-calendar-client-secret');
    if (inputGoogleClientSecret) inputGoogleClientSecret.value = googleClientSecret;
    const inputGoogleRefreshToken = document.getElementById('input-google-calendar-refresh-token');
    if (inputGoogleRefreshToken) inputGoogleRefreshToken.value = googleRefreshToken;
    
    // Dynamically build and update Google Calendar authorize link
    const updateGoogleLink = () => {
        const clientId = inputGoogleClientId ? inputGoogleClientId.value.trim() : "";
        const authLink = document.getElementById('lnk-google-calendar-authorize');
        if (authLink) {
            if (clientId) {
                authLink.style.display = 'flex';
            } else {
                authLink.style.display = 'none';
            }
        }
    };
    if (inputGoogleClientId) {
        inputGoogleClientId.addEventListener('input', updateGoogleLink);
    }
    updateGoogleLink();

    const lnkGoogleAuthorize = document.getElementById('lnk-google-calendar-authorize');
    if (lnkGoogleAuthorize) {
        lnkGoogleAuthorize.addEventListener('click', async (e) => {
            e.preventDefault();
            soundSynth.playClick();
            
            const clientId = inputGoogleClientId.value.trim();
            if (!clientId) return;
            
            // Generate PKCE code verifier and code challenge
            const verifier = generateCodeVerifier();
            localStorage.setItem("google_code_verifier", verifier);
            const challenge = await generateCodeChallenge(verifier);
            
            // Save client ID to localStorage so it is preserved when we redirect back
            localStorage.setItem("freja_google_calendar_client_id", clientId);
            
            // Also save it to server right away so it is recorded
            await this.saveKeysToServer({
                freja_google_calendar_client_id: clientId
            });
            
            const redirectUri = window.location.origin + '/api/google_calendar/callback';
            const scope = 'https://www.googleapis.com/auth/calendar';
            
            const oauthUrl = `https://accounts.google.com/o/oauth2/v2/auth` +
                `?response_type=code` +
                `&client_id=${encodeURIComponent(clientId)}` +
                `&redirect_uri=${encodeURIComponent(redirectUri)}` +
                `&scope=${encodeURIComponent(scope)}` +
                `&code_challenge=${encodeURIComponent(challenge)}` +
                `&code_challenge_method=S256` +
                `&access_type=offline` +
                `&prompt=consent` +
                `&state=${encodeURIComponent(window.location.origin)}`;
            
            window.location.href = oauthUrl;
        });
    }
    
    this.memory.apiKey = mem0Key;
    this.memory.enabled = mem0Enabled;
    this.memory.updateCapBadge();

    // Load camera settings
    window.FrejaCamera.init();
    const autoOptics = localStorage.getItem("freja_auto_optics") !== "false";
    
    const chkAutoOptics = document.getElementById('chk-auto-optics');
    if (chkAutoOptics) {
        chkAutoOptics.checked = autoOptics;
    }
    this.savedCameraId = window.FrejaCamera.savedCameraId;

    // Load tool permissions
    const weatherAllowed = localStorage.getItem("freja_tool_get_weather_allowed") === "true";
    const chkWeather = document.getElementById('chk-tool-get_weather');
    if (chkWeather) {
        chkWeather.checked = weatherAllowed;
    }

    const searchAllowed = localStorage.getItem("freja_tool_google_search_allowed") === "true";
    const chkSearch = document.getElementById('chk-tool-google_search');
    if (chkSearch) {
        chkSearch.checked = searchAllowed;
    }

    const codexExecAllowed = localStorage.getItem("freja_tool_execute_codex_code_allowed") === "true" || localStorage.getItem("freja_tool_run_code_allowed") === "true";
    const chkCodexExec = document.getElementById('chk-tool-execute_codex_code');
    if (chkCodexExec) {
        chkCodexExec.checked = codexExecAllowed;
    }

    const codexGitAllowed = localStorage.getItem("freja_tool_codex_git_ops_allowed") === "true";
    const chkCodexGit = document.getElementById('chk-tool-codex_git_ops');
    if (chkCodexGit) {
        chkCodexGit.checked = codexGitAllowed;
    }

    const codexAuditAllowed = localStorage.getItem("freja_tool_codex_audit_codebase_allowed") === "true" || localStorage.getItem("freja_tool_tool_analyze_code_allowed") === "true";
    const chkCodexAudit = document.getElementById('chk-tool-codex_audit_codebase');
    if (chkCodexAudit) {
        chkCodexAudit.checked = codexAuditAllowed;
    }

    const codexFixAllowed = localStorage.getItem("freja_tool_codex_run_and_fix_allowed") === "true";
    const chkCodexFix = document.getElementById('chk-tool-codex_run_and_fix');
    if (chkCodexFix) {
        chkCodexFix.checked = codexFixAllowed;
    }

    const googleCalendarAllowed = localStorage.getItem("freja_tool_manage_google_calendar_allowed") === "true";
    const chkGoogleCalendar = document.getElementById('chk-tool-manage_google_calendar');
    if (chkGoogleCalendar) {
        chkGoogleCalendar.checked = googleCalendarAllowed;
    }

    const capGoogleCalendar = document.getElementById('cap-google_calendar');
    if (capGoogleCalendar) {
        if (googleCalendarAllowed) {
            capGoogleCalendar.classList.add('active');
        } else {
            capGoogleCalendar.classList.remove('active');
        }
    }

    const learnTopicAllowed = localStorage.getItem("freja_tool_learn_topic_allowed") === "true";
    const chkLearnTopic = document.getElementById('chk-tool-learn_topic');
    if (chkLearnTopic) {
        chkLearnTopic.checked = learnTopicAllowed;
    }

    const getLearnedKnowledgeAllowed = localStorage.getItem("freja_tool_get_learned_knowledge_allowed") === "true";
    const chkGetLearnedKnowledge = document.getElementById('chk-tool-get_learned_knowledge');
    if (chkGetLearnedKnowledge) {
        chkGetLearnedKnowledge.checked = getLearnedKnowledgeAllowed;
    }

    const capLearning = document.getElementById('cap-learning');
    if (capLearning) {
        if (learnTopicAllowed || getLearnedKnowledgeAllowed) {
            capLearning.classList.add('active');
        } else {
            capLearning.classList.remove('active');
        }
    }

    this.applyTheme(theme);

    // Handle OAuth callback query parameters (e.g. Instagram link redirect)
    try {
        const params = new URLSearchParams(window.location.search);
        if (params.get("status") === "instagram_linked") {
            this.writeLog("INSTAGRAM ACCOUNT LINKED SUCCESSFULLY", "sys");
            window.history.replaceState({}, document.title, window.location.pathname);
        } else if (params.get("error")) {
            this.writeLog(`OAUTH ERROR: ${params.get("error")}`, "err");
            window.history.replaceState({}, document.title, window.location.pathname);
        }
    } catch (e) {}

    this.refreshBackendControlStatus();
};

FrejaUIController.prototype.refreshBackendControlStatus = async function(forceRefresh = false) {
    const self = this;
    const keys = this.serverKeys || {};

    // 1. Build dynamic tool permission switches in #settings-tools-container
    const toolsContainer = document.getElementById('settings-tools-container');
    if (toolsContainer && !toolsContainer.hasChildNodes()) {
        let metadataMap = {};
        try {
            metadataMap = await this.loadToolsMetadata();
        } catch (e) {}
        const entries = Object.values(metadataMap);
        const list = entries.length > 0 ? entries : Object.entries(typeof TOOL_DISPLAY_NAMES !== 'undefined' ? TOOL_DISPLAY_NAMES : {}).map(([name, displayName]) => ({
            name,
            displayName,
            permissionKey: `freja_tool_${name}_allowed`
        }));

        list.forEach(tool => {
            if (tool.name === "system_update") return;
            const permVal = keys[tool.permissionKey] !== undefined ? keys[tool.permissionKey] : localStorage.getItem(tool.permissionKey);
            const isChecked = permVal === "true" || permVal === true;
            const row = document.createElement('div');
            row.style.cssText = 'display: flex; justify-content: space-between; align-items: center; background: rgba(0,0,0,0.3); border: 1px solid var(--color-border); border-radius: 6px; padding: 8px 12px;';
            row.innerHTML = `
                <span style="font-size: 11px; font-family: var(--font-mono); color: var(--color-text);">${this.escapeHTML(tool.displayName)}</span>
                <label class="hud-switch">
                    <input type="checkbox" id="chk-tool-${this.escapeHTML(tool.name)}" data-permission-key="${this.escapeHTML(tool.permissionKey)}" ${isChecked ? 'checked' : ''}>
                    <span class="slider"></span>
                </label>
            `;
            toolsContainer.appendChild(row);
        });
    } else if (toolsContainer) {
        toolsContainer.querySelectorAll('input[type="checkbox"][data-permission-key]').forEach(chk => {
            const pk = chk.getAttribute('data-permission-key');
            const permVal = keys[pk] !== undefined ? keys[pk] : localStorage.getItem(pk);
            if (permVal !== undefined && permVal !== null) {
                chk.checked = permVal === "true" || permVal === true;
            }
        });
    }

    // 2. Database status
    try {
        const dbRes = await fetch('/api/system/db-status');
        if (dbRes.ok) {
            const dbData = await dbRes.json();
            const dbEl = document.getElementById('val-db-status');
            if (dbEl && dbData.label) {
                dbEl.textContent = dbData.label;
                dbEl.style.color = dbData.type === 'postgresql' ? '#00ff66' : 'var(--color-primary)';
            }
        }
    } catch (e) {}

    // 3. AI Provider & LLM status + Llama models
    const providerSelect = document.getElementById('key-freja_llm_provider');
    if (providerSelect && !keys.freja_llm_provider) {
        providerSelect.value = 'ollama';
    }
    try {
        const llmRes = await fetch('/api/system/llm-status' + (forceRefresh ? '?refresh=true' : ''));
        if (llmRes.ok) {
            const llmData = await llmRes.json();
            const providers = (llmData && llmData.providers) || {};
            const active = llmData ? llmData.active : null;
            const valEl = document.getElementById('val-llm-status');
            const labels = { ollama: 'LLAMA', gemini: 'GEMINI', auto: 'AUTO (LLAMA)', auto_gemini: 'AUTO (GEMINI)' };
            if (valEl) {
                if (active) {
                    const model = providers[active] ? providers[active].model : '';
                    valEl.textContent = (labels[active] || active.toUpperCase()) + (model ? ` (${model})` : '');
                    valEl.style.color = '#00ff66';
                } else {
                    valEl.textContent = 'NO PROVIDER ONLINE';
                    valEl.style.color = 'var(--color-error)';
                }
            }
            ['ollama', 'gemini'].forEach(name => {
                const light = document.getElementById('light-' + name);
                if (!light) return;
                const info = providers[name] || {};
                light.style.color = info.ok === true ? '#00ff66' : (info.ok === false ? 'var(--color-error)' : 'var(--color-text-muted)');
                light.title = info.detail || '';
            });
            if (providers.ollama && Array.isArray(providers.ollama.models) && providers.ollama.models.length > 0) {
                const selectOllama = document.getElementById('key-freja_ollama_model');
                if (selectOllama) {
                    const current = keys.freja_ollama_model || selectOllama.value || providers.ollama.model;
                    selectOllama.innerHTML = '';
                    providers.ollama.models.forEach(m => {
                        const opt = document.createElement('option');
                        opt.value = m;
                        opt.textContent = m;
                        selectOllama.appendChild(opt);
                    });
                    if (current && ![...selectOllama.options].some(o => o.value === current)) {
                        const opt = document.createElement('option');
                        opt.value = current;
                        opt.textContent = current;
                        selectOllama.appendChild(opt);
                    }
                    if (current) selectOllama.value = current;
                }
            }
        }
    } catch (e) {}

    // 4. Gemini dynamic models list
    try {
        const gemRes = await fetch('/api/system/gemini-models');
        if (gemRes.ok) {
            const models = await gemRes.json();
            const selectGem = document.getElementById('key-freja_gemini_model');
            if (selectGem && Array.isArray(models) && models.length > 0) {
                const selectedModel = keys.freja_gemini_model || selectGem.value;
                selectGem.innerHTML = '';
                models.forEach(m => {
                    const opt = document.createElement('option');
                    opt.value = m.id;
                    opt.textContent = m.name;
                    selectGem.appendChild(opt);
                });
                if (selectedModel && ![...selectGem.options].some(o => o.value === selectedModel)) {
                    const opt = document.createElement('option');
                    opt.value = selectedModel;
                    opt.textContent = selectedModel;
                    selectGem.appendChild(opt);
                }
                if (selectedModel) selectGem.value = selectedModel;
            }
        }
    } catch (e) {}

    // 5. Telegram Worker status
    try {
        const tgRes = await fetch('/api/telegram/status');
        if (tgRes.ok) {
            const tgData = await tgRes.json();
            const tgEl = document.getElementById('val-telegram-status');
            if (tgEl) {
                const isOnline = tgData.active || tgData.is_active;
                tgEl.textContent = isOnline ? 'AKTIV' : 'INAKTIV';
                tgEl.style.color = isOnline ? '#00ff66' : 'var(--color-text-muted)';
            }
        }
    } catch (e) {}

    // 6. Instagram link status
    try {
        const igRes = await fetch('/api/instagram/status');
        if (igRes.ok) {
            const igData = await igRes.json();
            const statusEl = document.getElementById('val-instagram-status');
            const actionsEl = document.getElementById('instagram-actions');
            if (statusEl && actionsEl) {
                if (igData.status === 'connected') {
                    statusEl.textContent = `CONNECTED (@${igData.username})`;
                    statusEl.style.color = '#00ff66';
                    actionsEl.innerHTML = `<button type="button" id="btn-disconnect-instagram" class="hud-btn btn-secondary" style="padding: 4px 10px; font-size: 11px; border-color: var(--color-error); color: var(--color-error);"><i class="fa-solid fa-link-slash"></i> Disconnect</button>`;
                    const btnDisc = document.getElementById('btn-disconnect-instagram');
                    if (btnDisc) {
                        btnDisc.addEventListener('click', async () => {
                            if (!confirm("Disconnect Instagram account?")) return;
                            await fetch('/api/instagram/status', { method: 'DELETE' });
                            self.refreshBackendControlStatus();
                        });
                    }
                } else {
                    statusEl.textContent = 'DISCONNECTED';
                    statusEl.style.color = 'var(--color-text-muted)';
                    actionsEl.innerHTML = `<button type="button" id="btn-link-instagram" class="hud-btn btn-primary" style="padding: 4px 10px; font-size: 11px;"><i class="fa-solid fa-link"></i> Link Account</button>`;
                    const btnLink = document.getElementById('btn-link-instagram');
                    if (btnLink) {
                        btnLink.addEventListener('click', async () => {
                            const cid = document.getElementById('key-freja_instagram_client_id')?.value.trim() || '';
                            const csec = document.getElementById('key-freja_instagram_client_secret')?.value.trim() || '';
                            await self.saveKeysToServer({
                                freja_instagram_client_id: cid,
                                freja_instagram_client_secret: csec
                            });
                            // /auth needs the admin token now (#18): fetch the dialog URL, then navigate.
                            try {
                                const res = await fetch('/api/instagram/auth?format=json');
                                const body = await res.json();
                                if (!res.ok || !body.url) throw new Error(body.detail || `HTTP ${res.status}`);
                                window.location.href = body.url;
                            } catch (err) {
                                console.error('[INSTAGRAM] Could not start the OAuth flow:', err);
                                self.writeLog(`INSTAGRAM LINK FAILED: ${err.message}`, 'warn');
                            }
                        });
                    }
                }
            }
        }
    } catch (e) {}
};

FrejaUIController.prototype.loadBackendSystemLogs = async function() {
    const container = document.getElementById('settings-system-logs');
    if (!container) return;
    try {
        const res = await fetch('/api/system/logs');
        if (!res.ok) return;
        const data = await res.json();
        const logs = data.logs || [];
        if (logs.length === 0) {
            container.innerHTML = '<div style="color: var(--color-text-muted);">No system logs recorded yet.</div>';
            return;
        }
        container.innerHTML = logs.map(item => {
            let color = 'var(--color-primary)';
            if (item.level === 'ERROR' || item.level === 'CRITICAL') color = 'var(--color-error)';
            else if (item.level === 'WARN' || item.level === 'WARNING') color = '#ffaa00';
            return `<div style="line-height: 1.4;"><span style="color: var(--color-text-muted);">[${this.escapeHTML(item.time)}]</span> <strong style="color: ${color};">[${this.escapeHTML(item.level)}]</strong> <span>${this.escapeHTML(item.message)}</span></div>`;
        }).join('');
        container.scrollTop = container.scrollHeight;
    } catch (e) {}
};
