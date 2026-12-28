/**
 * F.R.E.J.A. UI Controller - Tools & Background Task Monitors Module
 */

/**
 * Human-readable labels for the permission gateway. Purely cosmetic: a tool missing from
 * here just gets a humanized version of its registry name. This map must NOT decide which
 * tools may run - it used to, as a hand-maintained whitelist, and every tool added to the
 * backend registry without a matching entry here was refused client-side as an unknown
 * tool.
 * The set of callable tools now comes from /api/tools/metadata, i.e. the registry itself.
 */
const TOOL_DISPLAY_NAMES = {
    "get_weather": "Weather forecast",
    "google_search": "Google search",
    "manage_google_calendar": "Google Calendar",
    "execute_codex_code": "Code execution",
    "codex_git_ops": "Git operations",
    "codex_audit_codebase": "Code audit",
    "codex_run_and_fix": "Automatic code repair",
    "learn_topic": "Freja learning",
    "get_learned_knowledge": "Search the knowledge base",
    "system_update": "System update from GitHub",
    "read_project_file": "Read project file",
    "take_selfie": "Take selfie / Photo",
    "send_video_message": "Send video message",
    "run_windows_command": "Windows automation",
    "run_web_agent": "Autonomous Web Browser",
    "manage_projects": "Project Workspace",
    "capture_screen": "Desktop Screen Capture",
    "roburformaai_query": "RoburformaAI Health & Training",
    "roburformaai_log_workout": "Log Workout to RoburformaAI",
    "roburformaai_log_body_metrics": "Log Body Metrics to RoburformaAI",
    "familjeliv_query": "Familjeliv (read family calendar, shopping, meals)",
    "familjeliv_update": "Familjeliv (change family calendar, shopping, meals)",
    "pfsense_query": "pfSense Firewall (status, rules, logs, DHCP, audit)",
    "pfsense_manage": "pfSense Firewall (create/delete/apply rules)",
    "unifi_query": "UniFi Controller (APs, switches, clients, Wi-Fi, VLANs)",
    "unifi_manage": "UniFi Controller (adopt, restart, block, Wi-Fi settings)",
    "desktop_state": "Read the desktop (windows & elements)",
    "desktop_action": "Control the desktop (mouse & keyboard)",
    "run_desktop_agent": "Autonomous desktop agent",
    "run_powershell": "Run PowerShell command",
    "run_shell": "Run Linux shell (bash) command",
    "run_linux_command": "Linux automation",
    "manage_files": "Files in your home folder"
};

// Actions with their own "Allow always" key, so allowing a harmless action of a tool never
// also allows its risky ones (#21). Mirrors SEPARATELY_GATED_ACTIONS in
// backend/routes/tools.py, which is the authority.
const SEPARATELY_GATED_ACTIONS = {
    "run_windows_command": ["run_cmd"],
    "run_linux_command": ["run_cmd"],
    "manage_files": ["write", "append", "mkdir", "delete", "move", "copy"],
    "pfsense_query": ["api_get"],
    "unifi_query": ["api_get"]
};

// Tools that must be confirmed on every call ("Allow always" is never offered). Mirrors
// ALWAYS_CONFIRM_TOOLS in backend/routes/tools.py.
const ALWAYS_CONFIRM_TOOLS = ["run_powershell", "run_shell"];
// Actions of a tool that need a fresh confirmation on every call. Mirrors PER_CALL_ACTIONS in
// backend/routes/tools.py (the authority): "Allow always" for opening URLs must not also cover
// launching an arbitrary program (#119), nor may "Allow always" cover arbitrary firewall/UniFi
// API mutations (#180).
const PER_CALL_ACTIONS = {
    run_windows_command: ["open_app"],
    run_linux_command: ["open_app"],
    desktop_action: ["type", "shortcut", "multi_edit"],
    pfsense_manage: ["api_request"],
    unifi_manage: ["api_request"],
};

/** "get_weather" -> "Get weather" - fallback label for unlabelled tools. */
function humanizeToolName(name) {
    const words = String(name).replace(/_/g, " ").trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Builds the gateway's view of a tool from its registry name and permission key. */
function buildToolMetadata(name, permissionKey) {
    return {
        name: name,
        displayName: TOOL_DISPLAY_NAMES[name] || humanizeToolName(name),
        // Every registered tool declares a permission_key server-side; the derived
        // fallback only matters if metadata could not be fetched at all.
        permissionKey: permissionKey || `freja_tool_${name}_allowed`
    };
}

/**
 * Fetches (and caches for the session) the registry's tool list. Failures are not cached,
 * so a transient network error doesn't permanently degrade the gateway to fallback labels.
 */
FrejaUIController.prototype.loadToolsMetadata = function() {
    if (this._toolsMetadataPromise) return this._toolsMetadataPromise;

    const promise = (async () => {
        const res = await fetch("/api/tools/metadata");
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const list = await res.json();
        const map = {};
        (list || []).forEach((entry) => {
            if (entry && entry.name) {
                map[entry.name] = buildToolMetadata(entry.name, entry.permission_key);
            }
        });
        return map;
    })();

    promise.catch(() => { this._toolsMetadataPromise = null; });
    this._toolsMetadataPromise = promise;
    return promise;
};

FrejaUIController.prototype.handleToolCall = async function(call) {
    // Nothing runs while the Face Lock is engaged (#58).
    if (window.FrejaFaceAuth && window.FrejaFaceAuth.state && window.FrejaFaceAuth.state.isLocked) {
        this.writeLog(`TOOL CALL BLOCKED (HUD LOCKED): ${call.name}`, "warn");
        return { error: "The HUD is locked; tools cannot run until it is unlocked." };
    }
    this.writeLog(`TOOL CALL REQUESTED: ${call.name}`, "sys");
    if (window.FrejaIntelScanner) {
        window.FrejaIntelScanner.notifyToolStart(call.name, call.args);
    }

    let toolsMetadata = {};
    try {
        toolsMetadata = await this.loadToolsMetadata();
    } catch (err) {
        this.writeLog(`TOOL METADATA UNAVAILABLE: ${err.message}. Using derived permissions.`, "warn");
    }

    // Unknown names are no longer refused here. The backend is the authority on which
    // tools exist and which are authorized (is_tool_execution_authorized), and it answers
    // an unregistered name with a clear error - refusing client-side only hid tools the
    // backend was perfectly able to run.
    const tool = toolsMetadata[call.name] || buildToolMetadata(call.name, null);

    // Helper to execute tool via backend API
    const executeBackendTool = async (name, args) => {
        const res = await fetch("/api/tools/execute", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name, args })
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            const error = new Error(err.detail || `HTTP ${res.status}`);
            error.status = res.status;
            throw error;
        }
        const responseData = await res.json();
        
        // If the response contains a background task ID, start polling!
        if (responseData && responseData.task_id) {
            const taskId = responseData.task_id;
            this.writeLog(`BACKGROUND TASK INITIATED: ${taskId.substring(0, 8)}...`, "sys");
            
            if (name === "learn_topic") {
                this.pollLearningProgress(taskId);
                return {
                    status: "initiated",
                    task_id: taskId,
                    message: `The learning process for "${args.topic}" has started in the background. Progress can be followed in the terminal or in the Neural Learning Engine.`
                };
            }
            
            // Polling loop
            const pollResult = await new Promise((resolve, reject) => {
                const pollInterval = setInterval(async () => {
                    try {
                        const pollRes = await fetch(`/api/tools/status/${taskId}`);
                        if (!pollRes.ok) {
                            clearInterval(pollInterval);
                            reject(new Error(`Failed to poll status for task ${taskId}`));
                            return;
                        }
                        const statusData = await pollRes.json();
                        if (statusData.status === "success") {
                            clearInterval(pollInterval);
                            resolve(statusData.result);
                        } else if (statusData.status === "failed") {
                            clearInterval(pollInterval);
                            reject(new Error(statusData.error || "Background task failed."));
                        } else {
                            console.log(`[APP] Task ${taskId} is still processing...`);
                        }
                    } catch (err) {
                        clearInterval(pollInterval);
                        reject(err);
                    }
                }, 2000);
            });
            
            // Dispatch calendar update event to reload dashboard UI if needed
            if (name === "manage_google_calendar" && args && args.action && args.action !== "list") {
                console.log("[APP] Calendar modified. Dispatching freja-calendar-updated event.");
                window.dispatchEvent(new Event('freja-calendar-updated'));
            }
            return pollResult;
        }
        
        // Dispatch calendar update event to reload dashboard UI if needed
        if (name === "manage_google_calendar" && args && args.action && args.action !== "list") {
            console.log("[APP] Calendar modified. Dispatching freja-calendar-updated event.");
            window.dispatchEvent(new Event('freja-calendar-updated'));
        }
        return responseData;
    };
    
    // `git push` publishes to a remote and is hard to reverse, unlike the other
    // codex_git_ops actions (status/log/clone/checkout/commit stay local). It must
    // always be re-confirmed, even if the user previously chose "Allow always" for
    // Git operations in general. The backend enforces this independently too
    // (see is_tool_execution_authorized in backend/routes/tools.py) since the client
    // check is only a UX convenience, not the authority.
    const isGitPush = call.name === "codex_git_ops" && (call.args?.action || "").toLowerCase() === "push";
    // false, "git_push" or "per_call": how the gateway explains an always-confirm call.
    // run_windows_command run_cmd has its own "Allow always" key (#21), so permanently
    // allowing e.g. open_url never also allows arbitrary commands. Mirrors call_action() and
    // action_permission_key() in backend/routes/tools.py, which are the authority.
    const actionName = String(call.args?.action || call.args?.action_type || "").trim().toLowerCase();
    const isPerCallAction = (PER_CALL_ACTIONS[call.name] || []).includes(actionName);
    const isSafeModeNetworkChange = (call.name === "pfsense_manage" || call.name === "unifi_manage")
        && Boolean(call.args?.confirm)
        && String((this.serverKeys || {})[call.name === "pfsense_manage" ? "freja_pfsense_safe_mode" : "freja_unifi_safe_mode"] || "").trim().toLowerCase() !== "false";
    let confirmKind = isGitPush ? "git_push" : ((ALWAYS_CONFIRM_TOOLS.includes(call.name) || isPerCallAction || isSafeModeNetworkChange) ? "per_call" : false);
    // e.g. freja_tool_run_windows_command_run_cmd_allowed, freja_tool_manage_files_delete_allowed
    const permissionKey = (SEPARATELY_GATED_ACTIONS[call.name] || []).includes(actionName)
        ? `freja_tool_${call.name}_${actionName}_allowed`
        : tool.permissionKey;

    // Check permission (true/false from localStorage). Video messages and the read-only
    // RoburformaAI health query default to allowed while unset (camera/screen tools ask, #121).
    const storedPerm = localStorage.getItem(permissionKey);
    const isDefaultAllowed = tool.name === "send_video_message" || tool.name === "roburformaai_query";
    const isAllowed = !confirmKind && (storedPerm === "true" || (storedPerm === null && isDefaultAllowed));

    // The local "Allow always" flag is only a cache. If the backend (the authority) refuses
    // with 403, the cached flag is stale: drop it and ask the user again (#49.10).
    let needsPrompt = !isAllowed;
    if (isAllowed) {
        this.writeLog(`EXECUTING TOOL: ${tool.displayName}`, "sys");
        try {
            const result = await executeBackendTool(call.name, call.args);
            this.writeLog(`TOOL EXECUTION SUCCESS: ${tool.displayName}`, "sys");
            if (window.FrejaIntelScanner) {
                window.FrejaIntelScanner.notifyToolSuccess(call.name, call.args, result);
            }
            if (result && result.image_url) {
                const captionText = result.caption ? `\n*${result.caption}*` : '';
                this.appendChatMessage("assistant", `![Selfie](${result.image_url})${captionText}`, true);
            }
            return result;
        } catch (err) {
            if (err.status === 403) {
                this.writeLog(`SERVER REFUSED CACHED PERMISSION FOR ${tool.displayName}. ASKING AGAIN.`, "warn");
                if (storedPerm === "true") localStorage.removeItem(permissionKey);
                if (call.name === "pfsense_manage" || call.name === "unifi_manage") {
                    confirmKind = "per_call";
                }
                needsPrompt = true;
            } else {
                this.writeLog(`TOOL EXECUTION ERROR: ${err.message}`, "err");
                if (window.FrejaIntelScanner) {
                    window.FrejaIntelScanner.notifyToolError(call.name, call.args, err.message);
                }
                return { error: `Execution failed: ${err.message}` };
            }
        }
    }
    if (needsPrompt) {
        // Permission is not granted, ask the user!
        this.writeLog(`PERMISSION REQUIRED FOR TOOL: ${tool.displayName}`, "warn");
        
        // We return a Promise that resolves when the user allows or denies
        const allowed = await new Promise((resolve) => {
            this.appendPermissionRequest({ ...tool, permissionKey, toolPermissionKey: tool.permissionKey }, call.args, resolve, confirmKind);
        });
        
        if (allowed) {
            this.writeLog(`EXECUTING TOOL POST-APPROVAL: ${tool.displayName}`, "sys");
            try {
                const result = await executeBackendTool(call.name, call.args);
                this.writeLog(`TOOL EXECUTION SUCCESS: ${tool.displayName}`, "sys");
                if (window.FrejaIntelScanner) {
                    window.FrejaIntelScanner.notifyToolSuccess(call.name, call.args, result);
                }
                if (result && result.image_url) {
                    const captionText = result.caption ? `\n*${result.caption}*` : '';
                    this.appendChatMessage("assistant", `![Selfie](${result.image_url})${captionText}`, true);
                }
                return result;
            } catch (err) {
                this.writeLog(`TOOL EXECUTION ERROR: ${err.message}`, "err");
                if (window.FrejaIntelScanner) {
                    window.FrejaIntelScanner.notifyToolError(call.name, call.args, err.message);
                }
                return { error: `Execution failed: ${err.message}` };
            }
        } else {
            this.writeLog(`TOOL ACCESS DENIED BY USER: ${tool.displayName}`, "warn");
            if (window.FrejaIntelScanner) {
                window.FrejaIntelScanner.notifyToolError(call.name, call.args, "Permission denied by user");
            }
            return { error: "User denied permission to run this tool." };
        }
    }
};

FrejaUIController.prototype.appendPermissionRequest = function(tool, args, resolvePromise, confirmKind) {
    const chatHistory = document.getElementById('chat-history');
    const msgDiv = document.createElement('div');
    msgDiv.className = 'chat-msg system-msg permission-request-msg';

    const argsStr = JSON.stringify(args, null, 2);
    const safeArgsStr = window.FrejaMarkdown && window.FrejaMarkdown.escapeHTML 
        ? window.FrejaMarkdown.escapeHTML(argsStr) 
        : String(argsStr).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const safeToolName = String(tool.displayName || tool.name || '').replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

    const warningText = confirmKind === "git_push"
        ? `FREJA wants to run <strong>git push</strong> and publish local commits to the remote. This is not easily reversible and always requires confirmation, regardless of earlier settings for Git operations.`
        : confirmKind === "per_call"
        ? `FREJA wants to use <strong>${safeToolName}</strong>. It can change anything on your computer, so every call needs your confirmation. Check the command below.`
        : `FREJA is requesting access to the <strong>${safeToolName}</strong> tool in order to complete your request.`;

    // Always-confirm calls (git push, PowerShell) can never be permanently allowed from this
    // dialog - only "allow once" or "deny".
    const allowAlwaysButton = confirmKind ? '' :
        `<button class="hud-btn btn-secondary btn-allow-always" style="font-size: 10px; padding: 4px 10px;">Allow always</button>`;

    msgDiv.innerHTML = `
        <div class="msg-sender">[SECURITY GATEWAY]</div>
        <div class="msg-content glass-morphic" style="border-color: #fdd663; padding: 12px; margin-top: 5px; background: rgba(25, 20, 10, 0.45);">
            <h4 style="color: #fdd663; margin-top: 0; font-family: var(--font-display); font-size: 11px; letter-spacing: 1px;">
                <i class="fa-solid fa-shield-halved"></i> PERMISSION REQUEST REQUIRED
            </h4>
            <p style="font-size: 11px; margin: 6px 0; line-height: 1.4; color: #f8f9fa;">
                ${warningText}
            </p>
            <div style="background: rgba(0,0,0,0.6); border: 1px solid rgba(253, 214, 99, 0.2); border-radius: 4px; padding: 6px; font-family: var(--font-mono); font-size: 10px; color: #fdd663; margin-bottom: 10px; white-space: pre-wrap;">Arguments: ${safeArgsStr}</div>
            <div style="display: flex; gap: 8px;">
                <button class="hud-btn btn-primary btn-allow-once" style="background: #fdd663; border-color: #fdd663; color: #000; font-size: 10px; padding: 4px 10px;">Allow once</button>
                ${allowAlwaysButton}
                <button class="hud-btn btn-secondary btn-deny" style="border-color: #ff3b30; color: #ff3b30; font-size: 10px; padding: 4px 10px;">Deny</button>
            </div>
        </div>
    `;

    chatHistory.appendChild(msgDiv);
    chatHistory.scrollTop = chatHistory.scrollHeight;

    // Speak warning notification sound or synthesize a voice warning
    soundSynth.playNotify();

    const self = this;

    // Button Event Listeners
    const btnAllowOnce = msgDiv.querySelector('.btn-allow-once');
    const btnAllowAlways = msgDiv.querySelector('.btn-allow-always');
    const btnDeny = msgDiv.querySelector('.btn-deny');

    btnAllowOnce.addEventListener('click', async () => {
        soundSynth.playClick();
        msgDiv.remove();
        try {
            // Register a short-lived server-side grant so the backend (the authoritative
            // enforcement point) allows this single upcoming /api/tools/execute call.
            // Args are included so the backend can namespace the grant per git action
            // (a grant for `git log` must not also authorize a subsequent `git push`).
            await fetch('/api/tools/grant_once', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: tool.name, args })
            });
        } catch (err) {
            console.error('Failed to register one-time tool grant:', err);
        }
        self.writeLog(`TOOL PERMISSION GRANTED: ${tool.name} (ONCE)`, "sys");
        resolvePromise(true);
    });

    if (btnAllowAlways) btnAllowAlways.addEventListener('click', async () => {
        soundSynth.playClick();
        msgDiv.remove();
        // Persist server-side first: the backend is the authoritative enforcement point for
        // /api/tools/execute. Cache the flag locally only once the server saved it (#49.10).
        let saved = false;
        try {
            const res = await fetch('/api/keys', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ [tool.permissionKey]: "true" })
            });
            saved = res.ok;
            if (!res.ok) console.error(`Failed to persist tool permission to server: HTTP ${res.status}`);
        } catch (err) {
            console.error('Failed to persist tool permission to server:', err);
        }
        if (saved) {
            localStorage.setItem(tool.permissionKey, "true");
        } else {
            // Still honour the user's approval for this one call.
            self.writeLog(`COULD NOT SAVE "ALLOW ALWAYS" FOR ${tool.name}. ALLOWING THIS CALL ONLY.`, "warn");
            try {
                await fetch('/api/tools/grant_once', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name: tool.name, args })
                });
            } catch (err) {
                console.error('Failed to register one-time tool grant:', err);
            }
            resolvePromise(true);
            return;
        }
        // Sync UI checkbox if settings modal is open or loaded - only when the whole tool was
        // allowed, not a separately gated action such as run_cmd.
        const chk = document.getElementById(`chk-tool-${tool.name}`);
        if (chk && tool.permissionKey === (tool.toolPermissionKey || tool.permissionKey)) chk.checked = true;
        
        self.writeLog(`TOOL PERMISSION GRANTED: ${tool.name} (ALWAYS)`, "sys");
        resolvePromise(true);
    });
    
    btnDeny.addEventListener('click', () => {
        soundSynth.playError();
        msgDiv.remove();
        self.writeLog(`TOOL PERMISSION DENIED: ${tool.name}`, "sys");
        resolvePromise(false);
    });
};

FrejaUIController.prototype.pollLearningProgress = function(taskId) {
    const self = this;
    const progressContainer = document.getElementById('learning-active-status');
    const stageLabel = document.getElementById('learning-status-stage');
    const percentLabel = document.getElementById('learning-status-percent');
    const progressBar = document.getElementById('learning-status-bar');
    const topicInput = document.getElementById('learning-input-topic');
    const btnStartLearning = document.getElementById('btn-start-learning');
    
    if (progressContainer) progressContainer.style.display = 'block';
    
    const pollInterval = setInterval(async () => {
        try {
            const res = await fetch(`/api/tools/status/${taskId}`);
            if (!res.ok) {
                clearInterval(pollInterval);
                return;
            }
            const data = await res.json();
            
            if (data.status === "processing") {
                const pct = data.progress || 0;
                const stage = data.stage || "Scrapar webbsidor...";
                if (stageLabel) stageLabel.textContent = stage;
                if (percentLabel) percentLabel.textContent = `${pct}%`;
                if (progressBar) progressBar.style.width = `${pct}%`;
            } else if (data.status === "success") {
                clearInterval(pollInterval);
                self.writeLog("NEURAL LEARNING COMPLETED SUCCESSFULLY", "sys");
                soundSynth.playNotify();
                
                if (stageLabel) stageLabel.textContent = "Klar!";
                if (percentLabel) percentLabel.textContent = "100%";
                if (progressBar) progressBar.style.width = "100%";
                
                setTimeout(() => {
                    if (progressContainer) progressContainer.style.display = 'none';
                    if (btnStartLearning) btnStartLearning.disabled = false;
                    if (topicInput) {
                        topicInput.disabled = false;
                        topicInput.value = "";
                    }
                    self.loadLearningVaultUI();
                }, 2000);
            } else if (data.status === "cancelled") {
                clearInterval(pollInterval);
                self.writeLog("NEURAL LEARNING CANCELLED BY USER", "warn");
                soundSynth.playError();
                
                if (stageLabel) stageLabel.textContent = "Cancelled.";
                if (percentLabel) percentLabel.textContent = "0%";
                if (progressBar) progressBar.style.width = "0%";
                
                setTimeout(() => {
                    if (progressContainer) progressContainer.style.display = 'none';
                    if (btnStartLearning) btnStartLearning.disabled = false;
                    if (topicInput) topicInput.disabled = false;
                }, 2000);
            } else if (data.status === "failed") {
                clearInterval(pollInterval);
                self.writeLog(`NEURAL LEARNING FAILED: ${data.error}`, "err");
                soundSynth.playError();
                
                if (stageLabel) stageLabel.textContent = `Fel: ${data.error}`;
                
                setTimeout(() => {
                    if (progressContainer) progressContainer.style.display = 'none';
                    if (btnStartLearning) btnStartLearning.disabled = false;
                    if (topicInput) topicInput.disabled = false;
                }, 4000);
            }
        } catch (err) {
            console.error("Error polling learning status:", err);
        }
    }, 1500);
};
