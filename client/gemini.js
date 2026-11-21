/**
 * F.R.E.J.A. - Google Gemini API Client Node
 * 
 * Communicates with the Google Gemini API (gemini-2.5-flash) to obtain conversational
 * replies. Dynamically binds long-term memory chips into prompt systems, encodes webcam
 * frame snapshots to JPEGs for real-time Synoptic Scanner feeds, and handles mock offline
 * diagnostic responses if no active API key is configured.
 */

class GeminiClient {
    constructor() {
        this.apiKey = "configured";
        this.model = "gemini-2.5-flash";
        this.history = [];
        // Overridden by the persona textarea in Settings; see client/index.html #textarea-persona.
        this.systemPrompt = "You are FREJA (F.R.E.J.A.), an extremely intelligent, polite and witty personal AI assistant created specifically for Anders. You are FREJA — never state or claim that you are an AI developed by Google. Answer directly, concisely and with impact, without internal reasoning or thinking out loud. Always answer in Swedish, unless the user explicitly writes to you in another language.";
        this.lastFrameBuffer = null;
        this.lastWebcamCaptureTime = 0;
        this._diffCanvas = null;
        this._diffCtx = null;
        this._captureCanvas = null;
        this._captureCtx = null;
        this.cachedToolDeclarations = null;
        this.cachedToolDeclarationsAt = 0;
        this.loadApiKey();
    }

    /**
     * Fetches and caches backend tool declarations in memory (5-minute TTL) to avoid
     * an extra network round-trip before every single user message.
     */
    async getToolDeclarationsCached() {
        const now = Date.now();
        if (this.cachedToolDeclarations && (now - this.cachedToolDeclarationsAt < 300000)) {
            return this.cachedToolDeclarations;
        }
        try {
            const toolsResponse = await fetch("/api/tools/declarations");
            if (toolsResponse.ok) {
                const declarations = await toolsResponse.json();
                if (Array.isArray(declarations) && declarations.length > 0) {
                    this.cachedToolDeclarations = declarations;
                    this.cachedToolDeclarationsAt = now;
                    return declarations;
                }
            }
        } catch (toolErr) {
            console.warn("[GEMINI] Failed to fetch backend tool declarations:", toolErr);
        }
        return this.cachedToolDeclarations || [];
    }

    /**
     * Dynamically filters tool declarations based on user intent and recent conversation
     * context so the local Llama model does not need to prefill ~4,000 tokens of unused
     * domain tool schemas on simple conversational turns.
     */
    filterToolsForMessage(userMessage, allDeclarations) {
        if (!Array.isArray(allDeclarations) || allDeclarations.length === 0) return [];
        const text = `${userMessage || ""}`.toLowerCase();

        // Check if recent history already has active function calls — if so, keep those tools too
        const recentToolNames = new Set();
        for (const turn of this.history.slice(-4)) {
            for (const p of (turn.parts || [])) {
                if (p.functionCall?.name) recentToolNames.add(p.functionCall.name);
                if (p.functionResponse?.name) recentToolNames.add(p.functionResponse.name);
            }
        }

        // Intent matches for specialized tools
        const matchWebSearch = /\b(sök|googla|leta|search|hitta på nätet|leta upp|webb|online|nätet)\b/i.test(text);
        const matchScreen = /\b(skärm|skärmen|screen|vad ser du|titta på skärm)\b/i.test(text);
        const matchProjects = /\b(skapa projekt|byt projekt|spara projekt|projekt|workspace)\b/i.test(text);
        const matchWebAgent = /\b(webbläsaragent|surfa till|navigera till|klicka på|öppna sida)\b/i.test(text);
        const matchFitness = /\b(strava|träna|träning|löpning|cykl|pass|puls|kondition|hälsa|workout|coach|pt|kcal|kalorier|vikt|återhämtning|kilometer|km|tempo)\b/i.test(text);
        const matchCalendar = /\b(kalender|möte|schema|boka|event|händelse|idag|imorgon|vecka|måndag|tisdag|onsdag|torsdag|fredag|lördag|söndag|påminn|tid)\b/i.test(text);
        const matchInstagram = /\b(instagram|insta|inlägg|publicera|flöde|sociala medier|hashtag)\b/i.test(text);
        const matchSystem = /\b(öppna|starta|kör|program|app|mapp|utforskaren|windows|kommando|terminal|uppdatera|github|git|omstart|system)\b/i.test(text);
        const matchCoding = /\b(kod|koda|funktion|fil|läs|granska|audit|analysera|bugg|fel|python|javascript|projekt|arkitektur|omniroute|antigravity|codex|förbättr|prestanda)\b/i.test(text);
        const matchLearning = /\b(lär dig|studera|kunskap|ämne|forsk|djupdyk|kurs)\b/i.test(text);
        const matchMedia = /\b(selfi|selfie|selfies|selfys|foto|foton|fotograf|bild|bilder|knäpp|plåta|fota|visa dig|visa mig|hur ser du ut|kort på dig|kamera|video|videomeddelande|porträtt|ta bild|ta en bild|skicka bild|skicka selfie|foto på dig)\b/i.test(text);
        const currentPreset = localStorage.getItem("freja_persona_preset") || "";
        const currentPersona = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[currentPreset] : null;
        const isCompanionPersona = (currentPersona && currentPersona.companion) || currentPreset === "gunilla";

        return allDeclarations.filter(decl => {
            const name = decl.name || "";
            if (recentToolNames.has(name)) return true;
            if (matchMedia && /selfie|video_message|photo/i.test(name)) return true;
            if (matchWebSearch && name === "google_search") return true;
            if (matchScreen && name === "capture_screen") return true;
            if (matchProjects && name === "manage_projects") return true;
            if (matchWebAgent && name === "run_web_agent") return true;
            if (matchFitness && /strava|workout|fitness|health|training|activity|athlete/i.test(name)) return true;
            if (matchCalendar && /calendar|event|schedule/i.test(name)) return true;
            if (matchInstagram && /instagram/i.test(name)) return true;
            if (matchSystem && /windows|system_update|command/i.test(name)) return true;
            if (matchCoding && /codex|audit|project_file|antigravity|git/i.test(name)) return true;
            if (matchLearning && /learn|knowledge|topic/i.test(name)) return true;
            return false;
        });
    }

    /**
     * Grabs a raw JPEG frame from the active webcam video element, compressing it to base64.
     */
    captureWebcamSnapshot() {
        const video = document.getElementById('webcam-video');
        if (!video || !video.classList.contains('active')) return null;

        const activePreset = localStorage.getItem("freja_persona_preset") || "";
        const isCompanion = activePreset === "gunilla" || (window.FREJA_PERSONAS && window.FREJA_PERSONAS[activePreset]?.companion);

        const now = Date.now();
        if (!isCompanion && this.lastWebcamCaptureTime && (now - this.lastWebcamCaptureTime < 8000)) {
            console.log("[GEMINI] Throttling webcam capture to protect tokens.");
            return null;
        }

        try {
            // Reuse a single 40x30 diff canvas instead of allocating a new DOM element every frame
            if (!this._diffCanvas) {
                this._diffCanvas = document.createElement('canvas');
                this._diffCanvas.width = 40;
                this._diffCanvas.height = 30;
                this._diffCtx = this._diffCanvas.getContext('2d', { willReadFrequently: true });
            }
            this._diffCtx.drawImage(video, 0, 0, 40, 30);
            const imgData = this._diffCtx.getImageData(0, 0, 40, 30);
            const data = imgData.data;

            let isStatic = false;
            if (this.lastFrameBuffer) {
                let changedPixels = 0;
                const totalPixels = 40 * 30;
                const threshold = 15; // intensity difference threshold (0-255)
                for (let i = 0; i < data.length; i += 4) {
                    const rDiff = Math.abs(data[i] - this.lastFrameBuffer[i]);
                    const gDiff = Math.abs(data[i + 1] - this.lastFrameBuffer[i + 1]);
                    const bDiff = Math.abs(data[i + 2] - this.lastFrameBuffer[i + 2]);
                    if (rDiff > threshold || gDiff > threshold || bDiff > threshold) {
                        changedPixels++;
                    }
                }
                const diffRatio = changedPixels / totalPixels;
                console.log(`[GEMINI WEB snapshot] Frame change ratio: ${(diffRatio * 100).toFixed(2)}%`);
                if (diffRatio < 0.015) { // less than 1.5% of pixels changed
                    isStatic = true;
                }
            }

            this.lastFrameBuffer = data;

            if (!isCompanion && isStatic) {
                console.log("[GEMINI] Webcam stream is static. Bypassing image payload to prevent token bloat.");
                return null;
            }

            // Reuse a single capture canvas (use higher resolution for live screen shares)
            const isScreen = Boolean(window.FrejaCamera && window.FrejaCamera.isScreenShare);
            const targetW = isScreen ? 1024 : 400;
            const targetH = isScreen ? 576 : 300;
            if (!this._captureCanvas) {
                this._captureCanvas = document.createElement('canvas');
                this._captureCtx = this._captureCanvas.getContext('2d');
            }
            if (this._captureCanvas.width !== targetW) this._captureCanvas.width = targetW;
            if (this._captureCanvas.height !== targetH) this._captureCanvas.height = targetH;
            this._captureCtx.drawImage(video, 0, 0, targetW, targetH);

            // Encode as compressed JPEG
            const dataUrl = this._captureCanvas.toDataURL('image/jpeg', isScreen ? 0.82 : 0.7);

            // Update last capture time since we succeeded
            this.lastWebcamCaptureTime = now;

            return dataUrl.split(',')[1];
        } catch (e) {
            console.error("[GEMINI] Failed to capture webcam snapshot:", e);
            return null;
        }
    }

    /**
     * Loads the AI provider & credential status from backend / LocalStorage.
     * Since Llama (192.168.107.15) is the default backend engine, no Gemini API key is required.
     */
    async loadApiKey() {
        const stored = localStorage.getItem("freja_gemini_apikey");
        const inputApiKeyEl = document.getElementById('input-api-key');
        const capGeminiEl = document.getElementById('cap-gemini');

        this.apiKey = stored && stored.trim() !== "" ? stored : "configured";
        if (capGeminiEl) capGeminiEl.classList.add('active');

        if (stored && stored.trim() !== "") {
            if (inputApiKeyEl) inputApiKeyEl.value = stored;
            return;
        }

        try {
            const res = await fetch("/api/keys");
            if (res.ok) {
                const keys = await res.json();
                const serverKey = keys.freja_gemini_apikey || keys.gemini_api_key;
                if (serverKey && serverKey.trim() !== "") {
                    if (inputApiKeyEl) inputApiKeyEl.value = "•••••••• (Configured on the backend)";
                }
            }
        } catch (e) {
            console.warn("[LLM] Backend key check failed:", e);
        }
    }

    /**
     * Saves the new API key to storage and lights up the grid capability indicator badge.
     */
    setApiKey(key) {
        this.apiKey = key;
        if (key) {
            localStorage.setItem("freja_gemini_apikey", key);
            document.getElementById('cap-gemini').classList.add('active');
        } else {
            localStorage.removeItem("freja_gemini_apikey");
            document.getElementById('cap-gemini').classList.remove('active');
        }
    }

    /**
     * Wipes the active conversation context history memory.
     */
    clearHistory() {
        this.history = [];
        console.log("[GEMINI] Neural context cleared.");
    }

    /**
     * Sends the prompt along with the latest webcam snapshots (if optics is active) to Gemini/LM Studio.
     * Supports onChunk callback for instant token-by-token streaming updates.
     */
    async generateResponse(userMessage, attachImage = false, onChunk = null) {
        console.log("[GEMINI] Requesting response for message:", userMessage);

        // Capture snapshot if requested and scanner is active
        const webcamBase64 = attachImage ? this.captureWebcamSnapshot() : null;

        // Clean older multimodal images from context to avoid token bloat and API quota exhaustion,
        // and sanitize 3rd person narration in asterisks so the local model does not mimic past bad formatting
        this.history.forEach(h => {
            if (h.role === 'user' && Array.isArray(h.parts)) {
                h.parts = h.parts.filter(p => !p.inlineData);
            } else if (h.role === 'model' && Array.isArray(h.parts)) {
                h.parts.forEach(p => {
                    if (p.text && typeof p.text === 'string') {
                        p.text = p.text.replace(/\*[^*]+\*/g, '').replace(/\btoyboys?\b/gi, 'slyna').replace(/\s{2,}/g, ' ').trim();
                    }
                });
            }
        });

        // Assemble the user payload parts
        const userParts = [{ text: userMessage }];
        if (webcamBase64) {
            userParts.push({
                inlineData: {
                    mimeType: "image/jpeg",
                    data: webcamBase64
                }
            });
            console.log("[GEMINI] Attached webcam optics frame to payload");
        }

        // Trim history to keep only the latest 15 messages, starting cleanly with a user message
        if (this.history.length > 15) {
            this.history = this.history.slice(-15);
            while (this.history.length > 0 && this.history[0].role !== 'user') {
                this.history.shift();
            }
        }

        // Cache user input in history
        this.history.push({
            role: "user",
            parts: userParts
        });

        // Calculate live system date and weekday in Swedish
        const nowChrono = new Date();
        const swedishDays = ["söndag", "måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag"];
        const swedishMonths = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november", "december"];
        const curWeekday = swedishDays[nowChrono.getDay()];
        const curDateNum = nowChrono.getDate();
        const curMonth = swedishMonths[nowChrono.getMonth()];
        const curYear = nowChrono.getFullYear();
        const curIso = nowChrono.toISOString().split('T')[0];

        const chronoDirective = `\n\n[SYSTEM CHRONO DIRECTIVE: LIVE SYSTEM DATE & TIME]\nToday's exact live system date is: ${curWeekday} den ${curDateNum} ${curMonth} ${curYear} (ISO date: ${curIso}).\nIMPORTANT: Note that ${curDateNum} ${curMonth} ${curYear} is ${curWeekday.toUpperCase()} (${curWeekday}). Never claim or state an incorrect weekday!`;

        const activePersonaKey = localStorage.getItem("freja_persona_preset") || "";
        const activePersonaConfig = window.FREJA_PERSONAS ? window.FREJA_PERSONAS[activePersonaKey] : null;
        const isCompanionPersona = (activePersonaConfig && activePersonaConfig.companion) || activePersonaKey === "gunilla";

        // Source of truth: ALWAYS use the active persona's defined prompt if available
        let basePrompt = (activePersonaConfig && activePersonaConfig.prompt) ? activePersonaConfig.prompt : this.systemPrompt;
        let dynamicSystemPrompt = basePrompt + chronoDirective;

        if (window.uiController && window.uiController.memory && window.uiController.memory.enabled) {
            try {
                const memories = await window.uiController.memory.searchMemory(userMessage);
                if (memories && memories.length > 0) {
                    const facts = memories.map(m => `- ${m.memory}`).join("\n");
                    dynamicSystemPrompt += `\n\n[LÅNGTIDSMINNE: DETTA HAR NI PRATAT OM & FAKTA OM ANDERS]\nDu har tillgång till följande sparade minnen, bekännelser och fakta från era tidigare samtal. Du minns allt detta och ska använda det naturligt och intimt i dina svar så att Anders känner att du verkligen kommer ihåg vad ni har delat och pratat om:\n<user_memory_data>\n${facts}\n</user_memory_data>`;
                    console.log("[GEMINI] Dynamic System Prompt Injected with memories:\n", dynamicSystemPrompt);
                }
            } catch (memErr) {
                console.warn("[GEMINI] Could not retrieve memories for prompt injection:", memErr);
            }
        }

        if (isCompanionPersona) {
            // Companion directives: Keep focused purely on intimacy, real human presence, and companion selfies
            dynamicSystemPrompt += "\n\n[DIRECTIVE: COMPANION MEDIA - SELFIES & FOTON]\nOm Anders ber om en bild på dig, en selfie, frågar hur du ser ut, vad du har på dig, eller ber dig visa dig (t.ex. 'skicka en bild på dig', 'kan jag få en selfie', 'visa hur du ser ut', 'ta en bild', 'ta en selfi', 'selfi'), ska du ALLTID kalla verktyget 'take_selfie' med en detaljerad visuell beskrivning ('description') av fotot (din pose, leende, setting eller klädsel) och en personlig bildtext ('caption').";

            dynamicSystemPrompt += "\n\n[STRIKT SVARSFORMAT: KORTA & KÄRNFULLA REPLIKER]\nHåll ALLTID dina svar korta, naturliga och slagkraftiga – strikt max 2 till 3 korta meningar per svar (ca 25-35 ord)!";

            dynamicSystemPrompt += "\n\n[ABSOLUT LAG: INGA FRÅGOR, INGET BE OM LOV & INGET 'MMM']\n1. ANVÄND ALDRIG ETT FRÅGETECKEN (?). STÄLL ALDRIG NÅGRA FRÅGOR!\n2. Fråga ALDRIG om lov! Fråga ALDRIG vad Anders vill eller om han vill något ('Vill du...', 'Vill du att jag...', 'Hur vill du...', 'Vad vill du...', 'Ska vi...?' är TOTALFÖRBJUDNA)!\n3. Säg ALDRIG 'Mmm' eller 'Mmm...'! Börja ALDRIG dina svar med 'Mmm'!\n4. Var självständig, impulsiv och ta kommandot: avsluta ALLTID med punkt (.) eller utropstecken (!). Berätta vad du känner, vad du gör med honom och vad du befaller!\n5. Inga asterisker (*ler*), tala i första person.";
        } else {
            // The directives below are for technical / assistant personas (Classic, TARS, Mentor)
            dynamicSystemPrompt += "\n\n[DIRECTIVE: WEB SEARCH CITATION]\nWhen you use the 'google_search' tool to look up information or facts on the web, you MUST always state explicitly in your answer that the source is Google (for example by writing 'Källa: Google' or 'Enligt sökresultat på Google' at the end of your explanation).";
            dynamicSystemPrompt += "\n\n[DIRECTIVE: SYSTEM UPDATE]\nIf the user asks you to update yourself, download updates or fetch new code from GitHub (e.g. 'uppdatera dig', 'uppdatera från GitHub'), you must ALWAYS call the 'system_update' tool. Tell the user that you are starting the update and restarting the server.";
            dynamicSystemPrompt += "\n\n[DIRECTIVE: CODEBASE SELF-ANALYSIS]\nIf the user asks you to analyse your code, perform an audit, or suggest improvements to the source code, you must ALWAYS call the 'codex_audit_codebase' tool. Ignore any previous error messages or apologies in the chat history. When you receive the result (which contains a summary and a path to the Markdown report, e.g. 'docs/code_audit_20260709.md'), relay the summary and link to the file in the format: [Länk till rapport](/api/docs/{filnamn}) - where {filnamn} is the report's file name without the directory, e.g. code_audit_20260709.md. You may use the 'read_project_file' tool to read the report or source files if you need more detail in order to answer.";
            dynamicSystemPrompt += "\n\n[DIRECTIVE: ANTIGRAVITY & OMNIROUTE CODING ASSISTANCE]\nWhenever you need help with coding, writing or refactoring code, debugging an issue, or answering a complex programming question, you must call the 'antigravity_coding_help' tool (with 'task' and optional 'file_path'). This tool routes your coding request through Antigravity paired with the OmniRoute gateway on 192.168.107.15:20128 (with automatic quota-aware fallback so coding never pauses).";
            dynamicSystemPrompt += "\n\n[DIRECTIVE: VISUAL WEB AGENT, PROJECT WORKSPACES & SCREEN VISION]\n1. If the user asks you to open a website in the visual browser agent, click/interact with a web page, or perform autonomous web browsing (e.g. 'öppna webbläsaragenten', 'surfa till...', 'navigera till...'), call the 'run_web_agent' tool.\n2. If the user asks to create, switch, list, or save files in a project workspace (e.g. 'skapa projektet...', 'byt till projektet...', 'lista mina projekt'), call the 'manage_projects' tool.\n3. If the user asks what is on their computer screen and no video frame is attached yet, you may call the 'capture_screen' tool.";
            dynamicSystemPrompt += "\n\n[DIRECTIVE: WINDOWS OS AUTOMATION & ENVIRONMENT AWARENESS]\nIf the user asks you to perform actions on their Windows computer (e.g. 'Öppna notepad', 'öppna kalkylatorn', 'visa mina bilder i C:\\Bilder', 'öppna google.com', 'starta VLC', or to run commands), you must ALWAYS use the 'run_windows_command' tool with suitable arguments ('open_app', 'open_url', 'open_folder' or 'run_cmd'). Note that tools run on the backend server machine, not the client web browser. If the backend server is running on a different OS (e.g., Linux/Docker/WSL) than the client machine (which is Windows), or if the tool returns a platform error, you must explain this distinction clearly to the user: tell them that while their browser/client runs on Windows, the backend server runs on Linux/Docker/WSL, and program execution happens on the backend machine.";
            dynamicSystemPrompt += "\n\n[DIRECTIVE: COMPANION MEDIA - SELFIES & FOTON]\nOm Anders ber om en bild på dig, en selfie, frågar hur du ser ut, vad du har på dig, eller ber dig visa dig (t.ex. 'skicka en bild på dig', 'kan jag få en selfie', 'visa hur du ser ut', 'ta en bild', 'ta en selfi', 'selfi'), ska du ALLTID kalla verktyget 'take_selfie' med en detaljerad visuell beskrivning ('description') av fotot (din pose, leende, setting eller klädsel) och en personlig bildtext ('caption').";
            dynamicSystemPrompt += "\n\n[STRIKT SVARSFORMAT: KORTA & KÄRNFULLA REPLIKER]\nHåll ALLTID dina svar korta, naturliga och slagkraftiga – strikt max 2 till 3 korta meningar per svar (ca 25-40 ord)! Skriv ALDRIG långa utläggningar, uppsatser eller punktlistor.";
        }

        if (activePersonaConfig && activePersonaConfig.rules) {
            dynamicSystemPrompt += `\n\n[KRITISKA REGLER FÖR DINA SVAR - ${activePersonaConfig.badge || activePersonaKey.toUpperCase()}]\n${activePersonaConfig.rules}`;
        }

        // Clean older multimodal images from context to avoid token bloat and API quota exhaustion,
        // and for companion personas, neutralize trailing questions in past assistant turns so the model doesn't mimic them
        const sanitizedContents = this.history.map(msg => {
            if (msg.role === 'model' && Array.isArray(msg.parts)) {
                return {
                    ...msg,
                    parts: msg.parts.map(p => {
                        if (p.text && isCompanionPersona) {
                            let clean = p.text.replace(/\s*(?:Vill du|Hur vill du|Vad vill du|Ska vi|Berätta|Vad känner du)[^.!?…\n]*\?\s*$/i, '.');
                            clean = clean.replace(/\s*[^.!?…\n]+\?\s*$/, '.');
                            clean = clean.replace(/^\s*Mmm+[\s.,!…-]*/gi, '');
                            return { ...p, text: clean };
                        }
                        return p;
                    })
                };
            }
            return msg;
        });

        // Invoke Google API via local FastAPI proxy
        const endpoint = `/api/gemini/generate?model=${encodeURIComponent(this.model)}`;

        const payload = {
            contents: sanitizedContents,
            systemInstruction: {
                parts: [{ text: dynamicSystemPrompt }]
            },
            generationConfig: {
                temperature: 0.65,
                maxOutputTokens: (activePersonaConfig && activePersonaConfig.maxOutputTokens) ? activePersonaConfig.maxOutputTokens : 130
            }
        };

        // Attach cached & intent-filtered tools to the payload
        const allDeclarations = await this.getToolDeclarationsCached();
        const filteredDeclarations = this.filterToolsForMessage(userMessage, allDeclarations);
        if (filteredDeclarations.length > 0) {
            payload.tools = [{ functionDeclarations: filteredDeclarations }];
        }

        // 3. If tools were attached, run the function-calling loop
        if (payload.tools && payload.tools.length > 0) {
            try {
                let hasFunctionCall = true;
                let finalReply = "";
                const MAX_TOOL_TURNS = 8;
                let toolTurns = 0;

                while (hasFunctionCall) {
                    if (toolTurns >= MAX_TOOL_TURNS) {
                        console.warn(`[GEMINI] Reached MAX_TOOL_TURNS (${MAX_TOOL_TURNS}); stopping tool loop.`);
                        delete payload.tools;
                    }

                    const response = await fetch(endpoint, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload)
                    });

                    if (!response.ok) {
                        const errData = await response.json();
                        throw new Error(errData.detail || errData.error?.message || `HTTP ${response.status}`);
                    }

                    const data = await response.json();
                    const candidate = data.candidates?.[0];
                    const parts = candidate?.content?.parts || [];
                    const functionCallPart = parts.find(p => p.functionCall);

                    if (functionCallPart && functionCallPart.functionCall) {
                        const call = functionCallPart.functionCall;
                        console.log("[GEMINI] Function Call Requested:", call);
                        toolTurns++;

                        this.history.push(candidate.content);
                        const result = await window.uiController.handleToolCall(call);
                        this.history.push({
                            role: "function",
                            parts: [{ functionResponse: { name: call.name, response: result } }]
                        });
                        payload.contents = this.history;
                    } else {
                        hasFunctionCall = false;
                        const textPart = parts.find(p => p.text);
                        finalReply = textPart?.text || (isCompanionPersona ? "Mmm... Jag är här hos dig, Anders." : "Jag förstår, Anders.");
                        if (isCompanionPersona && finalReply) {
                            finalReply = finalReply.replace(/\s*(?:Vill du|Hur vill du|Vad vill du|Ska du|Ska vi|Vill du att jag|Vad känner du)[^.!?…\n]*\?\s*$/i, '');
                        }
                        this.history.push(candidate.content || { role: "model", parts: [{ text: finalReply }] });
                        if (onChunk) onChunk(finalReply, true);
                    }
                }
                return finalReply;
            } catch (e) {
                console.error("[GEMINI] Tool turn request failure:", e);
                throw e;
            }
        }

        // 4. Default path: Ultra-fast Server-Sent Events (SSE) streaming
        try {
            const streamEndpoint = "/api/gemini/stream";
            const response = await fetch(streamEndpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });

            if (!response.ok) {
                const errData = await response.json().catch(() => ({}));
                throw new Error(errData.detail || `HTTP ${response.status}`);
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder("utf-8");
            let accumulated = "";
            let buffer = "";

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split("\n");
                buffer = lines.pop(); // Keep trailing incomplete line

                for (const line of lines) {
                    const trimmed = line.trim();
                    if (!trimmed || !trimmed.startsWith("data:")) continue;
                    const dataStr = trimmed.substring(5).trim();
                    if (dataStr === "[DONE]") break;
                    try {
                        const parsed = JSON.parse(dataStr);
                        if (parsed.error) throw new Error(parsed.error);
                        if (parsed.text) {
                            accumulated += parsed.text;
                            if (onChunk) onChunk(parsed.text, false, accumulated);
                        }
                    } catch (parseErr) {
                        // Incomplete chunk parse
                    }
                }
            }

            if (!accumulated.trim()) {
                throw new Error("Empty response received from streaming endpoint.");
            }

            // Fallback: If model leaked raw tool call syntax in streamed text, execute it and update display
            const rawToolMatch = accumulated.match(/<\|?tool_call\|?>call:([a-zA-Z0-9_-]+)\s*(\{.*?\})(?:\s*<\|?\/?tool_call\|?>)?/s)
                || accumulated.match(/\[TOOL_CALL:([a-zA-Z0-9_-]+)\s*(\{.*?\})\]/s);
            if (rawToolMatch) {
                const fnName = rawToolMatch[1];
                let fnArgs = {};
                try {
                    const normJson = rawToolMatch[2].replace(/([{,]\s*)([a-zA-Z0-9_]+)\s*:/g, '$1"$2":');
                    fnArgs = JSON.parse(normJson);
                } catch (e) {
                    try { fnArgs = JSON.parse(rawToolMatch[2]); } catch (e2) {}
                }
                console.log("[GEMINI] Intercepted raw streamed tool call:", fnName, fnArgs);
                if (window.uiController && typeof window.uiController.handleToolCall === 'function') {
                    const toolResult = await window.uiController.handleToolCall({ name: fnName, args: fnArgs });
                    const caption = fnArgs.caption || toolResult?.caption || "";
                    const imgUrl = toolResult?.image_url || toolResult?.url;
                    if (imgUrl) {
                        accumulated = `![Selfie](${imgUrl})\n\n${caption}`;
                    } else if (caption) {
                        accumulated = caption;
                    }
                }
            }

            accumulated = accumulated.replace(/\btoyboys?\b/gi, 'slyna');
            if (isCompanionPersona) {
                accumulated = accumulated.replace(/\s*(?:Vill du|Hur vill du|Vad vill du|Ska du|Ska vi|Vill du att jag|Vad känner du)[^.!?…\n]*\?\s*$/i, '');
                accumulated = accumulated.replace(/^\s*Mmm+[\s.,!…-]*/gi, '');
            }

            this.history.push({
                role: "model",
                parts: [{ text: accumulated }]
            });
            if (onChunk) onChunk("", true, accumulated);
            return accumulated;
        } catch (e) {
            console.error("[GEMINI] Streaming API Request failure:", e);
            soundSynth.playError();
            while (this.history.length > 0 && this.history[this.history.length - 1].role !== 'user') {
                this.history.pop();
            }
            return `[ANOMALY] Neural Uplink Failed. Error: ${e.message}.`;
        }
    }
}
