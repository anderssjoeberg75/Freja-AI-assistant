/**
 * F.R.E.J.A. - Neural Long-Term Memory Engine (Mem0 & Virtual Local Sandbox)
 * 
 * Interacts with Mem0.ai's REST-API v3 to store, delete, and retrieve semantic engrams.
 * If no API key is specified, it gracefully runs in Virtual Sandbox mode, persisting
 * facts inside the browser's localStorage and using the Gemini model in the background
 * to filter/extract new facts from conversation exchanges.
 */

class FrejaMemoryEngine {
    constructor(geminiClientReference = null) {
        this.apiKey = "";
        // True when the backend holds a Mem0 key. The key itself never reaches the browser
        // (app.js purges it from localStorage); /api/mem0/* uses the server copy (#32).
        this.serverConfigured = false;
        this.userId = "freja_user";
        this.enabled = true;
        this.gemini = geminiClientReference;
        this.loadSettings();
    }

    /**
     * Loads Mem0 API key and status states from LocalStorage.
     */
    loadSettings() {
        const storedKey = localStorage.getItem("freja_mem0_apikey");
        const storedEnabled = localStorage.getItem("freja_mem0_enabled");
        
        if (storedKey) {
            this.apiKey = storedKey;
            console.log("[MEM0] Loaded API key from LocalStorage");
        }
        
        this.enabled = storedEnabled !== "false"; // Default is true
        this.updateCapBadge();
    }

    /**
     * Commits Mem0 settings modifications to storage and updates capabilities badges.
     */
    saveSettings(key, enabled) {
        this.apiKey = key;
        this.enabled = enabled;
        
        if (key) {
            localStorage.setItem("freja_mem0_apikey", key);
        } else {
            localStorage.removeItem("freja_mem0_apikey");
        }
        
        localStorage.setItem("freja_mem0_enabled", enabled ? "true" : "false");
        this.updateCapBadge();
    }

    /**
     * Synchronizes the capability grid badge in the HUD layout.
     */
    updateCapBadge() {
        const capBadge = document.getElementById('cap-memory');
        if (capBadge) {
            if (this.enabled) {
                capBadge.classList.add('active');
            } else {
                capBadge.classList.remove('active');
            }
        }
    }

    /**
     * Checks if the engine is running in sandbox mode (i.e. no API key configured).
     */
    isSandboxMode() {
        return !(this.apiKey || this.serverConfigured);
    }

    /**
     * Records whether the backend has a Mem0 key, so a page reload doesn't drop to sandbox.
     */
    setServerConfigured(configured) {
        this.serverConfigured = Boolean(configured);
        this.updateCapBadge();
    }

    /**
     * Returns a status text descriptor of the active memory mode.
     */
    getEngineStatusText() {
        if (!this.enabled) return "OFFLINE (DEACTIVATED)";
        if (this.isSandboxMode()) return "ACTIVE (VIRTUAL SANDBOX)";
        return "ONLINE (MEM0.AI)";
    }

    /**
     * Extracts and saves facts from a user-assistant conversation exchange.
     */
    async addMemory(userMsg, assistantMsg) {
        if (!this.enabled) return null;
        
        if (!this.isSandboxMode()) {
            // Channel A: Real Mem0 REST API transaction via local backend proxy
            try {
                const response = await fetch("/api/mem0/add", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({
                        messages: [
                            { role: "user", content: userMsg },
                            { role: "assistant", content: assistantMsg }
                        ],
                        user_id: this.userId
                    })
                });
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                const data = await response.json();
                console.log("[MEM0] Memory added successfully:", data);
                return data;
            } catch (e) {
                console.error("[MEM0] API Error adding memory:", e);
            }
        }

        // Channel B: Fall back to local virtual Sandbox
        return this.addLocalSandboxMemory(userMsg, assistantMsg);
    }

    /**
     * Uses Gemini/Llama (if available) or linguistic heuristics to harvest facts, saving them locally.
     */
    async addLocalSandboxMemory(userMsg, assistantMsg) {
        let extractedFacts = [];
        
        // Method A: Ask AI model to parse facts out of the interaction
        if (this.gemini && this.gemini.apiKey) {
            try {
                console.log("[SANDBOX] Extracting facts using Gemini model...");
                const endpoint = `/api/gemini/generate`;
                // The extracted facts are re-injected into Freja's system prompt and shown in
                // the memory vault, so the model is told to write them in Swedish.
                const prompt = `You are the memory module of the AI assistant Freja.
Extract ALL new personal facts, habits, preferences, interests or important conversation topics that the user (Anders) or the assistant shared in the conversation below.
Write each fact in Swedish as one clear sentence (e.g. "Anders gillar kaffe på morgonen.").
Reply ONLY with a JSON object of the form {"facts": ["fact 1", "fact 2"]}. If nothing new came up, reply {"facts": []}.
Conversation:
User: "${userMsg}"
Assistant: "${assistantMsg}"`;

                const response = await fetch(endpoint, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        contents: [{ role: "user", parts: [{ text: prompt }] }],
                        generationConfig: {
                            temperature: 0.1,
                            maxOutputTokens: 300,
                            responseMimeType: "application/json"
                        }
                    })
                });
                
                if (response.ok) {
                    const data = await response.json();
                    let rawText = data.candidates?.[0]?.content?.parts?.[0]?.text || "";
                    if (rawText) {
                        rawText = rawText.replace(/```(?:json)?/gi, '').replace(/```/g, '').trim();
                        const jsonMatch = rawText.match(/\{[\s\S]*\}/);
                        if (jsonMatch) rawText = jsonMatch[0];
                        try {
                            const parsed = JSON.parse(rawText);
                            let list = [];
                            if (parsed && Array.isArray(parsed.facts)) {
                                list = parsed.facts;
                            } else if (parsed && Array.isArray(parsed.personliga_fakta)) {
                                list = parsed.personliga_fakta;
                            } else if (parsed && typeof parsed === 'object') {
                                for (const val of Object.values(parsed)) {
                                    if (Array.isArray(val)) list.push(...val);
                                    else if (typeof val === 'object' && val !== null) {
                                        for (const innerVal of Object.values(val)) {
                                            if (Array.isArray(innerVal)) list.push(...innerVal);
                                        }
                                    }
                                }
                            }
                            extractedFacts = list.map(f => String(f).trim()).filter(f => f.length > 3);
                            console.log("[SANDBOX] Parsed facts:", extractedFacts);
                        } catch (parseErr) {
                            console.warn("[SANDBOX] JSON parse failed, extracting quoted sentences:", parseErr);
                            const matches = [...rawText.matchAll(/"([^"]{5,})"/g)].map(m => m[1]);
                            extractedFacts = matches.filter(m => !m.includes("facts") && !m.includes("personliga_fakta"));
                        }
                    }
                }
            } catch (e) {
                console.warn("[SANDBOX] AI extraction failed, falling back to heuristics:", e);
            }
        }

        // Method B: Heuristic string processing rules as a lightweight offline backup.
        if (extractedFacts.length === 0) {
            const text = (userMsg || "").toLowerCase();
            const aText = (assistantMsg || "").toLowerCase();

            if (text.includes("jag heter ") || text.includes("mitt namn är ")) {
                const name = userMsg.replace(/jag heter |mitt namn är /i, "").trim().split(/[ .,!]/)[0];
                extractedFacts.push(`Användarens namn är ${name}.`);
            }
            if (text.includes("intresserad av ") || text.includes("intresserar mig för ")) {
                const interest = userMsg.substring(userMsg.toLowerCase().indexOf("för ") !== -1 ? userMsg.toLowerCase().indexOf("för ") + 4 : userMsg.toLowerCase().indexOf("av ") + 3).trim();
                extractedFacts.push(`Anders är intresserad av ${interest}.`);
            }
            if (text.includes("gillar att ") || text.includes("tycker om att ")) {
                const activity = userMsg.substring(userMsg.toLowerCase().indexOf("att ") + 4).trim();
                extractedFacts.push(`Anders gillar att ${activity}.`);
            } else if (text.includes("gillar ") || text.includes("älskar ")) {
                const item = userMsg.replace(/jag gillar |jag älskar /i, "").trim();
                extractedFacts.push(`Anders gillar ${item}.`);
            }
            if (text.includes("bor i ")) {
                const city = userMsg.substring(userMsg.toLowerCase().indexOf("i ") + 2).trim().split(/[ .,!]/)[0];
                extractedFacts.push(`Anders bor i ${city}.`);
            }

            // Fallback conversational capture: ensure meaningful user stories & shares are always preserved
            if (extractedFacts.length === 0 && userMsg && userMsg.trim().length > 12) {
                const trimmed = userMsg.trim();
                const isCommand = /^(öppna|starta|kör|hjälp|rensa|visa|ta bild|selfie|avsluta|stäng|omstart)\b/i.test(trimmed);
                if (!isCommand) {
                    extractedFacts.push(`Anders delade: "${trimmed.replace(/\s+/g, ' ')}"`);
                }
            }
        }

        // Commit facts to localStorage if newly discovered
        if (extractedFacts.length > 0) {
            let localMemories = this.getLocalMemories();
            extractedFacts.forEach(fact => {
                if (!localMemories.some(m => m.text.toLowerCase() === fact.toLowerCase())) {
                    localMemories.push({
                        id: 'mem_' + Date.now() + '_' + Math.random().toString(36).substr(2, 5),
                        text: fact,
                        created_at: new Date().toISOString()
                    });
                }
            });
            localStorage.setItem("freja_local_memories", JSON.stringify(localMemories));
            console.log("[SANDBOX] Local memories updated:", localMemories);
            return { message: "Local facts stored." };
        }
        return null;
    }

    /**
     * Reads saved local engrams array from localStorage, ensuring initial foundational facts exist.
     */
    getLocalMemories() {
        const stored = localStorage.getItem("freja_local_memories");
        let memories = stored ? JSON.parse(stored) : [];
        if (!Array.isArray(memories) || memories.length === 0) {
            memories = [
                {
                    id: 'mem_init_1',
                    text: 'User name is Anders.',
                    created_at: new Date().toISOString()
                }
            ];
            localStorage.setItem("freja_local_memories", JSON.stringify(memories));
        }
        return memories;
    }

    /**
     * Manually creates a new engram card within active storage channels.
     */
    async addMemoryManual(text) {
        if (!text || !this.enabled) return false;
        
        if (!this.isSandboxMode()) {
            try {
                const response = await fetch("/api/mem0/add", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({
                        messages: [{ role: "user", content: text }],
                        user_id: this.userId
                    })
                });
                return response.ok;
            } catch (e) {
                console.error("[MEM0] API manual insert failed:", e);
            }
        }
        
        let localMemories = this.getLocalMemories();
        localMemories.push({
            id: 'mem_' + Date.now() + '_' + Math.random().toString(36).substr(2, 5),
            text: text,
            created_at: new Date().toISOString()
        });
        localStorage.setItem("freja_local_memories", JSON.stringify(localMemories));
        return true;
    }

    /**
     * Normalizes a mem0 API response into a plain array of memory objects. mem0 wraps list
     * responses in an envelope ({"results": [...]}, sometimes {"memories": [...]}) rather
     * than returning a bare array - accepting either shape here (plus a literal bare array,
     * in case a future API version returns one) avoids silently treating every real response
     * as empty.
     */
    unwrapMemoryList(data) {
        if (Array.isArray(data)) return data;
        if (data && Array.isArray(data.results)) return data.results;
        if (data && Array.isArray(data.memories)) return data.memories;
        return [];
    }

    /**
     * Queries memories matching user queries (injects results into the system prompts).
     */
    async searchMemory(query) {
        if (!this.enabled) return [];
        
        if (!this.isSandboxMode()) {
            try {
                const response = await fetch("/api/mem0/search", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({
                        query: query,
                        filters: { user_id: this.userId },
                        top_k: 5
                    }),
                    signal: AbortSignal.timeout ? AbortSignal.timeout(600) : undefined
                });
                if (response.ok) {
                    const data = await response.json();
                    // mem0's v3 search endpoint wraps results as {"results": [...]}, not a
                    // bare array - Array.isArray(data) was false on every real response, so
                    // this returned [] unconditionally for anyone with a working API key,
                    // silently disabling memory retrieval entirely with no error anywhere.
                    return this.unwrapMemoryList(data);
                }
            } catch (e) {
                console.error("[MEM0] API Search failed:", e);
            }
        }

        // Sandbox: Keyword matching fallback + recent memory grounding
        const localMemories = this.getLocalMemories();
        if (!Array.isArray(localMemories) || localMemories.length === 0) return [];

        const cleanQuery = (query || "").toLowerCase();
        // Common greeting/filler words shouldn't restrict memories to zero
        const greetingWords = new Set(["hej", "hallå", "tjena", "läget", "hur", "mår", "god", "morgon", "dag", "kväll", "freja", "du", "jag", "är", "det", "och", "att", "som", "på", "i", "en", "ett"]);
        const rawKeywords = cleanQuery.split(/[\s,?.!]+/).filter(w => w.length > 2);
        const specificKeywords = rawKeywords.filter(w => !greetingWords.has(w));

        let scored = [];
        if (specificKeywords.length > 0) {
            scored = localMemories
                .map(m => {
                    let score = 0;
                    const text = (m.text || "").toLowerCase();
                    specificKeywords.forEach(keyword => {
                        if (text.includes(keyword)) score += 2;
                    });
                    return { ...m, score };
                })
                .filter(m => m.score > 0)
                .sort((a, b) => b.score - a.score);
        }

        // If no keyword matches or query is a general greeting, ALWAYS return recent memories so context is never lost!
        const resultIds = new Set(scored.map(m => m.id));
        const recent = localMemories.slice(-8).reverse();
        for (const rm of recent) {
            if (!resultIds.has(rm.id) && scored.length < 8) {
                scored.push(rm);
                resultIds.add(rm.id);
            }
        }

        return scored.slice(0, 8).map(m => ({ id: m.id, memory: m.text }));
    }

    /**
     * Fetches all registered memories from active channels.
     */
    async getAllMemories() {
        if (!this.enabled) return [];

        if (!this.isSandboxMode()) {
            try {
                const response = await fetch("/api/mem0/all", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({
                        filters: { user_id: this.userId }
                    })
                });
                if (response.ok) {
                    const data = await response.json();
                    return this.unwrapMemoryList(data).map(m => ({ id: m.id, memory: m.memory }));
                }
            } catch (e) {
                console.error("[MEM0] API Get All failed:", e);
            }
        }

        return this.getLocalMemories().map(m => ({ id: m.id, memory: m.text }));
    }

    /**
     * Purges a single memory engram by its unique identifier.
     */
    async deleteMemory(memoryId) {
        if (!this.enabled) return false;

        // getAllMemories()/searchMemory() never mix sources - they return EITHER the real
        // mem0 results OR the local sandbox list, never both - so the current mode alone
        // tells us where any given displayed ID came from. The previous check instead
        // guessed from the ID's shape (isNaN(parseInt(id)) && !id.startsWith("mem_")), but
        // parseInt() stops at the first non-digit character, so real mem0 UUIDs starting
        // with a decimal digit (~5 of every 8) parsed to a non-NaN number and were routed to
        // the wrong (no-op) branch - the delete silently never reached the API at all.
        if (!this.isSandboxMode()) {
            try {
                const response = await fetch(`/api/mem0/delete/${encodeURIComponent(memoryId)}`, {
                    method: "DELETE"
                });
                return response.ok;
            } catch (e) {
                console.error("[MEM0] API Delete failed:", e);
            }
        }

        let localMemories = this.getLocalMemories();
        const originalLength = localMemories.length;
        localMemories = localMemories.filter(m => m.id !== memoryId);
        localStorage.setItem("freja_local_memories", JSON.stringify(localMemories));
        return localMemories.length < originalLength;
    }

    /**
     * Clears all saved engrams from servers and local storage arrays.
     */
    async deleteAllMemories() {
        if (!this.enabled) return false;

        if (!this.isSandboxMode()) {
            try {
                const response = await fetch(`/api/mem0/wipe?user_id=${encodeURIComponent(this.userId)}`, {
                    method: "DELETE"
                });
                if (response.ok) {
                    console.log("[MEM0] Wiped server memories.");
                }
            } catch (e) {
                console.error("[MEM0] API Wipe All failed:", e);
            }
        }

        localStorage.removeItem("freja_local_memories");
        console.log("[SANDBOX] Wiped local memories.");
        return true;
    }
}
