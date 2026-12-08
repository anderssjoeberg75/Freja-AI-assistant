/**
 * F.R.E.J.A. UI Controller - Dashboards & Loaders Module
 */

FrejaUIController.prototype.loadMemoryVaultUI = async function () {
    const memoriesList = document.getElementById('memories-list');
    const memoryCount = document.getElementById('memory-count');
    const statusVal = document.getElementById('memory-engine-status');

    const isSandbox = this.memory.isSandboxMode();
    statusVal.textContent = this.memory.getEngineStatusText();
    if (isSandbox) {
        statusVal.className = "status-val status-sandbox";
    } else {
        statusVal.className = "status-val status-online";
    }

    memoriesList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Loading memory engrams...</div>';

    try {
        const memories = await this.memory.getAllMemories();
        memoryCount.textContent = memories.length;

        if (memories.length === 0) {
            memoriesList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO MEMORY FRAGMENTS DETECTED]</div>';
            return;
        }

        memoriesList.innerHTML = "";
        memories.forEach(m => {
            const card = document.createElement('div');
            card.className = "memory-engram-card";

            card.innerHTML = `
                <div class="memory-engram-text">${this.escapeHTML(m.memory)}</div>
                <button class="memory-engram-delete-btn" data-id="${m.id}" title="Delete this engram" aria-label="Delete this engram">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            const delBtn = card.querySelector('.memory-engram-delete-btn');
            delBtn.addEventListener('click', async () => {
                soundSynth.playClick();
                const memId = delBtn.getAttribute('data-id');
                card.style.opacity = '0.5';
                const success = await this.memory.deleteMemory(memId);
                if (success) {
                    this.writeLog("ENGRAM PURGED SECURELY", "sys");
                    card.remove();
                    const currentCount = parseInt(memoryCount.textContent) - 1;
                    memoryCount.textContent = currentCount;
                    if (currentCount === 0) {
                        memoriesList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO MEMORY FRAGMENTS DETECTED]</div>';
                    }
                } else {
                    card.style.opacity = '1';
                    this.writeLog("PURGE SYSTEM REFUSED OPERATIONAL DIRECTIVE", "err");
                    soundSynth.playError();
                }
            });

            memoriesList.appendChild(card);
        });

    } catch (e) {
        console.error("[MEM0] UI Load error:", e);
        memoriesList.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[ALLVARLIGT FEL: KUNDE INTE SYNKRONISERA MINNE]</div>';
    }
};

FrejaUIController.prototype.loadTelegramDashboardUI = async function () {
    const tokenInput = document.getElementById('telegram-input-token');
    const chatIdInput = document.getElementById('telegram-input-chat-id');
    const botStatus = document.getElementById('telegram-bot-status');
    const telegramList = document.getElementById('telegram-list');

    if (!telegramList) return;

    try {
        const res = await fetch('/api/telegram/status');
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);

        const status = await res.json();

        // Set inputs if they aren't active/focused
        if (tokenInput && document.activeElement !== tokenInput) {
            tokenInput.value = status.token_masked || "";
        }
        if (chatIdInput && document.activeElement !== chatIdInput) {
            chatIdInput.value = status.chat_id || "";
        }

        // Set status label
        if (botStatus) {
            if (status.is_active) {
                botStatus.textContent = "AKTIV (AVLYSSNAR)";
                botStatus.style.color = "var(--color-primary)";
            } else {
                botStatus.textContent = "INAKTIV (NYCKLAR SAKNAS)";
                botStatus.style.color = "var(--color-error)";
            }
        }

        // Render logs
        if (!status.recent_messages || status.recent_messages.length === 0) {
            telegramList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[INGEN AKTIVITET LOGGAD]</div>';
            return;
        }

        telegramList.innerHTML = "";
        status.recent_messages.forEach(msg => {
            const line = document.createElement('div');
            line.className = "log-line";
            line.style.fontSize = "11px";
            line.style.marginBottom = "4px";
            line.style.fontFamily = "var(--font-mono)";

            const timeSpan = document.createElement('span');
            timeSpan.className = "log-time";
            timeSpan.textContent = msg.time + " ";

            const tagSpan = document.createElement('span');
            if (msg.authorized) {
                tagSpan.className = "log-tag tag-sys";
                tagSpan.textContent = "[TELEGRAM] ";
            } else {
                tagSpan.className = "log-tag tag-err";
                tagSpan.textContent = "[UNAUTH] ";
            }

            line.appendChild(timeSpan);
            line.appendChild(tagSpan);

            const textNode = document.createTextNode(`Chat ${msg.chat_id}: ${msg.text}`);
            line.appendChild(textNode);

            telegramList.appendChild(line);
        });

    } catch (e) {
        console.error("[TELEGRAM] UI load error:", e);
        telegramList.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[ERROR FETCHING STATUS]</div>';
    }
};

FrejaUIController.prototype.loadGoogleCalendarDashboardUI = async function () {
    const calendarList = document.getElementById('google-calendar-list');
    if (!calendarList) return;

    // Set start/end input defaults to today and tomorrow if empty
    const startInput = document.getElementById('google-calendar-input-start');
    const endInput = document.getElementById('google-calendar-input-end');
    if (startInput && !startInput.value) {
        const now = new Date();
        const startISO = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        startInput.value = startISO;
    }
    if (endInput && !endInput.value) {
        const nextHour = new Date(new Date().getTime() + 60 * 60 * 1000);
        const endISO = new Date(nextHour.getTime() - nextHour.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        endInput.value = endISO;
    }

    calendarList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Loading the calendar...</div>';

    try {
        const res = await fetch('/api/google_calendar/data?days=30');
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);

        const events = await res.json();
        if (events.length === 0) {
            calendarList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO EVENTS FOUND]</div>';
            return;
        }

        calendarList.innerHTML = "";
        events.forEach(evt => {
            const item = document.createElement('div');
            item.className = "google-calendar-log-item";
            item.style.display = "flex";
            item.style.justifyContent = "space-between";
            item.style.alignItems = "flex-start";
            item.style.padding = "8px";
            item.style.borderBottom = "1px solid rgba(0, 242, 254, 0.08)";
            item.style.fontSize = "11px";
            item.style.fontFamily = "var(--font-mono)";

            const formatDateTime = (isoStr) => {
                if (!isoStr) return "";
                const parts = isoStr.split('T');
                if (parts.length === 2) {
                    return `${parts[0]} ${parts[1].substring(0, 5)}`;
                }
                return isoStr;
            };

            const startFormatted = formatDateTime(evt.start_time);
            const endFormatted = formatDateTime(evt.end_time);

            const locInfo = evt.location ? ` <span style="color: var(--color-accent);"><i class="fa-solid fa-location-dot"></i> ${this.escapeHTML(evt.location)}</span>` : "";
            const descInfo = evt.description ? `<div style="color: var(--color-text-muted); margin-top: 2px; font-size: 10px; font-style: italic; white-space: pre-wrap;">${this.escapeHTML(evt.description)}</div>` : "";

            item.innerHTML = `
                <div style="flex: 1; color: var(--color-text-bright); margin-right: 10px;">
                    <strong style="color: var(--color-primary); font-size: 12px;">${this.escapeHTML(evt.summary)}</strong>${locInfo}
                    <div style="color: var(--color-text-muted); margin-top: 2px;">Tid: ${startFormatted} - ${endFormatted}</div>
                    ${descInfo}
                </div>
                <div style="display: flex; gap: 5px; align-self: center;">
                    <button class="calendar-edit-btn" title="Edit event" aria-label="Edit event" style="background: transparent; border: none; color: var(--color-primary); cursor: pointer; padding: 2px 6px;">
                        <i class="fa-solid fa-pencil"></i>
                    </button>
                    <button class="calendar-delete-btn" title="Delete event" aria-label="Delete event" style="background: transparent; border: none; color: #ff3b30; cursor: pointer; padding: 2px 6px;">
                        <i class="fa-solid fa-trash-can"></i>
                    </button>
                </div>
            `;

            // Bind Edit Action
            const editBtn = item.querySelector('.calendar-edit-btn');
            editBtn.addEventListener('click', () => {
                soundSynth.playClick();
                document.getElementById('google-calendar-input-id').value = evt.id;
                document.getElementById('google-calendar-input-summary').value = evt.summary;
                document.getElementById('google-calendar-input-start').value = evt.start_time.substring(0, 16);
                document.getElementById('google-calendar-input-end').value = evt.end_time.substring(0, 16);
                document.getElementById('google-calendar-input-description').value = evt.description || "";
                document.getElementById('google-calendar-input-location').value = evt.location || "";

                const btnSave = document.getElementById('btn-save-google-calendar-manual');
                if (btnSave) btnSave.innerHTML = `<i class="fa-solid fa-floppy-disk"></i> SAVE CHANGES`;

                const btnCancel = document.getElementById('btn-cancel-google-calendar-edit');
                if (btnCancel) btnCancel.style.display = "block";
            });

            // Bind Delete Action
            const delBtn = item.querySelector('.calendar-delete-btn');
            delBtn.addEventListener('click', async () => {
                if (!confirm(`Really delete the event "${evt.summary}"?`)) return;
                soundSynth.playClick();
                item.style.opacity = '0.5';
                try {
                    const delRes = await fetch(`/api/google_calendar/delete?id=${evt.id}`, { method: 'DELETE' });
                    const delData = await delRes.json();
                    if (delRes.ok && delData.status === 'success') {
                        this.writeLog(`CALENDAR EVENT "${evt.summary}" REMOVED`, "sys");
                        item.remove();
                        if (calendarList.children.length === 0) {
                            calendarList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO EVENTS FOUND]</div>';
                        }
                    } else {
                        throw new Error(delData.message || "Failed deleting");
                    }
                } catch (err) {
                    item.style.opacity = '1';
                    this.writeLog(`CALENDAR DELETE ERROR: ${err.message}`, "err");
                    soundSynth.playError();
                }
            });

            calendarList.appendChild(item);
        });
    } catch (err) {
        console.error("[CALENDAR] UI load error:", err);
        calendarList.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[ERROR LOADING THE CALENDAR]</div>';
    }
};

FrejaUIController.prototype.pollSyncStatus = async function (provider) {
    if (this[`syncInterval_${provider}`]) return; // already polling

    const self = this;
    const btn = document.getElementById(`btn-sync-${provider}-dashboard`);
    const btnAll = document.getElementById(`btn-sync-${provider}-all`);
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> SYNKAR...`;
    }
    if (btnAll) {
        btnAll.disabled = true;
        btnAll.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> SYNKAR...`;
    }

    const capItem = document.getElementById(`cap-${provider}`);
    if (capItem) {
        capItem.classList.add('syncing-blink');
    }

    self.writeLog(`SYNC BACKGROUND TASK STARTED FOR ${provider.toUpperCase()}`, "sys");

    let pollAttempts = 0;
    const maxPollAttempts = 60; // 2 minutes max polling timeout

    this[`syncInterval_${provider}`] = setInterval(async () => {
        pollAttempts++;
        if (pollAttempts > maxPollAttempts) {
            clearInterval(self[`syncInterval_${provider}`]);
            self[`syncInterval_${provider}`] = null;

            if (btn) {
                btn.disabled = false;
                btn.innerHTML = provider === 'google_calendar'
                    ? `<i class="fa-solid fa-arrows-rotate"></i> SYNC CALENDAR`
                    : `<i class="fa-solid fa-arrows-rotate"></i> SYNC DEVICE`;
            }
            if (btnAll) {
                btnAll.disabled = false;
                btnAll.innerHTML = `<i class="fa-solid fa-clock-rotate-left"></i> FETCH ALL HISTORY`;
            }
            if (capItem) {
                capItem.classList.remove('syncing-blink');
            }

            self.writeLog(`${provider.toUpperCase()} SYNC TIMEOUT: Synkroniseringen tog för lång tid`, "warn");
            return;
        }

        try {
            const res = await fetch('/api/sync/status');
            if (res.ok) {
                const statusData = await res.json();
                const state = statusData.states[provider];
                const error = statusData.errors[provider];

                if (state === 'success') {
                    clearInterval(self[`syncInterval_${provider}`]);
                    self[`syncInterval_${provider}`] = null;

                    if (btn) {
                        btn.disabled = false;
                        btn.innerHTML = provider === 'google_calendar'
                            ? `<i class="fa-solid fa-arrows-rotate"></i> SYNC CALENDAR`
                            : `<i class="fa-solid fa-arrows-rotate"></i> SYNC DEVICE`;
                    }
                    if (btnAll) {
                        btnAll.disabled = false;
                        btnAll.innerHTML = `<i class="fa-solid fa-clock-rotate-left"></i> FETCH ALL HISTORY`;
                    }
                    if (capItem) {
                        capItem.classList.remove('syncing-blink');
                    }

                    self.writeLog(`BACKGROUND SYNCHRONIZATION COMPLETED FOR ${provider.toUpperCase()}`, "sys");
                    soundSynth.playNotify();

                    if (provider === 'google_calendar') self.loadGoogleCalendarDashboardUI();

                } else if (state === 'auth_required' || state === 'rate_limited' || state === 'error') {
                    clearInterval(self[`syncInterval_${provider}`]);
                    self[`syncInterval_${provider}`] = null;

                    if (btn) {
                        btn.disabled = false;
                        btn.innerHTML = provider === 'google_calendar'
                            ? `<i class="fa-solid fa-arrows-rotate"></i> SYNC CALENDAR`
                            : `<i class="fa-solid fa-arrows-rotate"></i> SYNC DEVICE`;
                    }
                    if (btnAll) {
                        btnAll.disabled = false;
                        btnAll.innerHTML = `<i class="fa-solid fa-clock-rotate-left"></i> FETCH ALL HISTORY`;
                    }
                    if (capItem) {
                        capItem.classList.remove('syncing-blink');
                    }

                    self.writeLog(`${provider.toUpperCase()} SYNC ERROR: ${error}`, "err");
                    soundSynth.playError();
                }
            }
        } catch (err) {
            console.error(`Error polling sync status for ${provider}:`, err);
        }
    }, 2000);
};

FrejaUIController.prototype.loadCredentialsUI = async function () {
    const credsList = document.getElementById('credentials-list');
    if (!credsList) return;

    try {
        const res = await fetch("/api/learning/credentials");
        if (!res.ok) throw new Error("Failed to load credentials");
        const data = await res.json();

        if (data.length === 0) {
            credsList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; padding: 5px;">No saved logins...</div>';
            return;
        }

        credsList.innerHTML = "";
        const self = this;
        data.forEach(cred => {
            const item = document.createElement('div');
            item.style.display = 'flex';
            item.style.justifyContent = 'space-between';
            item.style.alignItems = 'center';
            item.style.background = 'rgba(255,255,255,0.03)';
            item.style.padding = '4px 6px';
            item.style.borderRadius = '3px';
            item.style.border = '1px solid rgba(255,255,255,0.05)';
            item.style.marginBottom = '2px';

            // Domain and username are stored data: insert them as text, never as HTML (#37).
            item.innerHTML = `
                <span class="cred-domain" style="color: var(--color-primary); flex: 1;"></span>
                <span class="cred-username" style="color: var(--color-text-muted); margin-right: 10px;"></span>
                <button class="btn-delete-cred hud-btn-icon" style="height: 18px; width: 18px; font-size: 9px; line-height: 18px; display: inline-flex; justify-content: center; align-items: center; border-color: rgba(255, 59, 48, 0.3); color: #ff3b30;" title="Delete login" aria-label="Delete login">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            item.querySelector('.cred-domain').textContent = cred.domain ?? '';
            item.querySelector('.cred-username').textContent = cred.username ?? '';
            item.querySelector('.btn-delete-cred').setAttribute('data-clean', cred.clean_domain ?? '');

            item.querySelector('.btn-delete-cred').addEventListener('click', async (e) => {
                const btn = e.currentTarget;
                const cleanDomain = btn.getAttribute('data-clean');
                if (confirm(`Delete the stored credentials for this domain?`)) {
                    soundSynth.playClick();
                    try {
                        const delRes = await fetch(`/api/learning/credentials/${encodeURIComponent(cleanDomain)}`, { method: "DELETE" });
                        if (delRes.ok) {
                            self.writeLog(`CREDENTIALS DELETED`, "sys");
                            self.loadCredentialsUI();
                        }
                    } catch (err) {
                        console.error(err);
                    }
                }
            });
            credsList.appendChild(item);
        });
    } catch (err) {
        console.error("Failed to load credentials UI:", err);
    }
};

FrejaUIController.prototype.loadLearningVaultUI = async function () {
    const vaultList = document.getElementById('knowledge-list');
    if (!vaultList) return;

    try {
        const res = await fetch("/api/learning/list");
        if (!res.ok) throw new Error("Failed to load learning list");
        const data = await res.json();

        if (data.length === 0) {
            vaultList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">No stored knowledge found...</div>';
            return;
        }

        vaultList.innerHTML = "";
        const self = this;
        data.forEach(entry => {
            const card = document.createElement('div');
            card.style.background = 'rgba(0, 0, 0, 0.25)';
            card.style.border = '1px solid var(--color-border)';
            card.style.borderRadius = '4px';
            card.style.padding = '10px';
            card.style.display = 'flex';
            card.style.flexDirection = 'column';
            card.style.gap = '8px';
            card.style.marginBottom = '8px';

            const sourcesMarkup = (entry.sources || [])
                .filter(src => src.url && (src.url.startsWith('https://') || src.url.startsWith('http://')))
                .map(src => `<a href="${self.escapeHTML(src.url)}" target="_blank" rel="noopener noreferrer" style="color: var(--color-primary); text-decoration: underline; margin-right: 10px;">${self.escapeHTML(src.title || src.url)}</a>`)
                .join(' ');

            card.innerHTML = `
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <h4 style="font-family: var(--font-display); font-size: 12px; color: var(--color-primary); margin: 0; text-transform: uppercase; letter-spacing: 0.5px;">${self.escapeHTML(entry.topic)}</h4>
                    <div style="display: flex; gap: 8px; align-items: center;">
                        <span style="font-family: var(--font-mono); font-size: 9px; color: var(--color-text-muted);">${self.escapeHTML(String(entry.timestamp ?? ''))}</span>
                        <button class="btn-delete-knowledge hud-btn-icon" data-id="${self.escapeHTML(String(entry.id ?? ''))}" style="height: 20px; width: 20px; font-size: 10px; border-color: rgba(255,59,48,0.3); color: #ff3b30;" title="Delete knowledge" aria-label="Delete knowledge">
                            <i class="fa-solid fa-trash-can"></i>
                        </button>
                    </div>
                </div>
                <p style="font-family: var(--font-mono); font-size: 11px; margin: 0; line-height: 1.3; color: var(--color-text-muted);">${self.escapeHTML(entry.summary)}</p>
                
                <button class="btn-toggle-notes hud-btn btn-secondary" style="height: 22px; font-family: var(--font-display); font-size: 9px; padding: 0 8px; align-self: flex-start;">VISA DETALJERADE ANTECKNINGAR</button>
                
                <div class="detailed-notes-container" style="display: none; background: rgba(0,0,0,0.3); border: 1px solid rgba(255,255,255,0.05); padding: 10px; border-radius: 3px; font-family: var(--font-mono); font-size: 11px; line-height: 1.4; color: #eceff1; max-height: 250px; overflow-y: auto; margin-top: 5px;">
                    ${window.FrejaMarkdown ? window.FrejaMarkdown.parseMarkdown(entry.detailed_notes) : self.escapeHTML(String(entry.detailed_notes ?? ''))}
                    
                    <div style="margin-top: 10px; border-top: 1px dashed rgba(255,255,255,0.1); padding-top: 8px; font-size: 10px; color: var(--color-text-muted);">
                        <strong>Sources:</strong> ${sourcesMarkup || 'No sources given'}
                    </div>
                </div>
            `;

            // Toggle details handler
            const btnToggle = card.querySelector('.btn-toggle-notes');
            const detailsContainer = card.querySelector('.detailed-notes-container');
            btnToggle.addEventListener('click', () => {
                soundSynth.playClick();
                if (detailsContainer.style.display === 'none') {
                    detailsContainer.style.display = 'block';
                    btnToggle.textContent = 'HIDE DETAILED NOTES';
                } else {
                    detailsContainer.style.display = 'none';
                    btnToggle.textContent = 'VISA DETALJERADE ANTECKNINGAR';
                }
            });

            // Delete handler
            card.querySelector('.btn-delete-knowledge').addEventListener('click', async (e) => {
                const knowledgeId = e.currentTarget.getAttribute('data-id');
                if (confirm(`Are you sure you want to delete all stored knowledge about "${entry.topic}"?`)) {
                    soundSynth.playClick();
                    try {
                        const delRes = await fetch(`/api/learning/delete/${knowledgeId}`, { method: "DELETE" });
                        if (delRes.ok) {
                            self.writeLog(`KNOWLEDGE ENTRY DELETED: ${entry.topic}`, "sys");
                            self.loadLearningVaultUI();
                        }
                    } catch (err) {
                        console.error(err);
                    }
                }
            });

            vaultList.appendChild(card);
        });
    } catch (err) {
        console.error("Failed to load learning vault UI:", err);
    }
};


