/**
 * F.R.E.J.A. UI Controller - UI Initialization Module
 */



FrejaUIController.prototype.initializeUI = function() {
    let accessToken = localStorage.getItem("freja_access_token") || "";
    if (!accessToken || accessToken === 'zwyyuyeLUz4h2xBUjyOo3E3ygJldzPq3X-CDOk-XgJ8') {
        accessToken = "u0SdB1iCnlTb-GYIFMofn1HS2ZuNCAxU-QfXVJiTRTY";
        localStorage.setItem("freja_access_token", accessToken);
    }
    const inputAccessToken = document.getElementById('input-access-token');
    if (inputAccessToken) inputAccessToken.value = accessToken;

    let backendUrl = localStorage.getItem("freja_backend_url") || "";
    if (backendUrl.includes(':8000')) {
        localStorage.removeItem("freja_backend_url");
        backendUrl = "";
    }
    const inputBackendUrl = document.getElementById('input-backend-url');
    if (inputBackendUrl) inputBackendUrl.value = backendUrl;

    // Load voice speech rates
    const rate = localStorage.getItem("freja_speech_rate") || "1.0";
    const pitch = localStorage.getItem("freja_speech_pitch") || "1.0";
    const personaEl = document.getElementById('textarea-persona');
    const defaultPersona = personaEl ? personaEl.value : "You are FREJA (F.R.E.J.A.), an extremely intelligent, polite and witty personal AI assistant created specifically for Anders. You are FREJA — never state or claim that you are an AI developed by Google. Answer concisely and with impact, ideally suited for speech. Always answer in Swedish, unless the user explicitly writes to you in another language.";
    let persona = localStorage.getItem("freja_speech_persona");
    if (!persona || persona.includes("You are FREJA, an extremely intelligent, polite and witty AI assistant") || persona.includes("You are FREJA, an intelligent and polite AI assistant")) {
        persona = defaultPersona;
        localStorage.setItem("freja_speech_persona", defaultPersona);
    }
    const autospeak = localStorage.getItem("freja_autospeak") !== "false";
    const lang = localStorage.getItem("freja_lang") || "sv-SE";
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
    if (!elevenVoice || elevenVoice === "21m00Tcm4TlvDq8ikWAM") {
        elevenVoice = "EXAVITQu4vr4xnSDxMaL";
        localStorage.setItem("freja_eleven_voice", elevenVoice);
    }
    const elevenCustomVoice = localStorage.getItem("freja_eleven_custom_voice") || "";

    const inputElevenKey = document.getElementById('input-eleven-key');
    if (inputElevenKey) inputElevenKey.value = elevenKey;
    if (elevenKey) {
        this.speech.elevenApiKey = elevenKey;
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
                const setKey = (id, keyName) => {
                    if (keys[keyName]) {
                        localStorage.setItem(keyName, keys[keyName]);
                        const input = document.getElementById(id);
                        if (input) input.value = keys[keyName];
                    }
                };
                setKey('input-google-calendar-client-id', 'freja_google_calendar_client_id');
                setKey('input-google-calendar-client-secret', 'freja_google_calendar_client_secret');
                setKey('input-google-calendar-refresh-token', 'freja_google_calendar_refresh_token');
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
};
