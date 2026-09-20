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
                <button class="memory-engram-delete-btn" data-id="${m.id}" title="Delete this engram">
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

FrejaUIController.prototype.renderActivityLapsTable = function (laps) {
    if (!laps || !Array.isArray(laps) || laps.length === 0) {
        return ''; // Hide table if no laps
    }

    const formatPace = (speedMs) => {
        if (!speedMs || speedMs <= 0) return '–';
        const totalSecs = Math.round(1000 / speedMs);
        const mins = Math.floor(totalSecs / 60);
        const secs = totalSecs % 60;
        return `${mins}:${secs < 10 ? '0' : ''}${secs} /km`;
    };

    const formatDuration = (secs) => {
        if (!secs || secs <= 0) return '–';
        const mins = Math.floor(secs / 60);
        const s = Math.round(secs % 60);
        return `${mins}:${s < 10 ? '0' : ''}${s}`;
    };

    const formatDistance = (m) => {
        if (!m || m <= 0) return '–';
        if (m >= 1000) return `${(m / 1000).toFixed(2)} km`;
        return `${Math.round(m)} m`;
    };

    const rowsHtml = laps.map(lap => {
        const intensity = (lap.intensity_type || 'ACTIVE').toUpperCase();
        let intensityColor = 'var(--color-primary)';
        if (intensity === 'REST') intensityColor = 'var(--color-text-muted)';
        else if (intensity === 'WARMUP' || intensity === 'COOLDOWN') intensityColor = '#ffb020';

        return `
            <tr style="border-bottom: 1px solid rgba(255, 255, 255, 0.05); font-size: 11px; font-family: var(--font-mono);">
                <td style="padding: 4px 8px; text-align: center; color: var(--color-primary); font-weight: bold;">#${lap.lap_index}</td>
                <td style="padding: 4px 8px; text-align: right; color: var(--color-text-bright);">${formatDistance(lap.distance_m)}</td>
                <td style="padding: 4px 8px; text-align: right; color: var(--color-text-bright);">${formatDuration(lap.duration_s)}</td>
                <td style="padding: 4px 8px; text-align: right; color: var(--color-text-bright);">${formatPace(lap.avg_speed)}</td>
                <td style="padding: 4px 8px; text-align: right; color: var(--color-text-bright);">${lap.avg_hr ? lap.avg_hr + ' bpm' : '–'}</td>
                <td style="padding: 4px 8px; text-align: center;">
                    <span style="font-size: 9px; padding: 1px 5px; border-radius: 3px; background: rgba(255,255,255,0.05); border: 1px solid ${intensityColor}; color: ${intensityColor};">${intensity}</span>
                </td>
            </tr>
        `;
    }).join('');

    return `
        <div class="activity-laps-container" style="margin-top: 10px; background: rgba(0, 0, 0, 0.3); border: 1px solid var(--color-border); border-radius: 4px; padding: 10px;">
            <div style="font-family: var(--font-display); font-size: 10px; color: var(--color-primary); letter-spacing: 0.5px; margin-bottom: 8px; display: flex; align-items: center; gap: 5px;">
                <i class="fa-solid fa-list-ol"></i> LAP SPLITS / INTERVALLER (${laps.length} varv)
            </div>
            <table style="width: 100%; border-collapse: collapse;">
                <thead>
                    <tr style="border-bottom: 1px solid var(--color-border); font-family: var(--font-display); font-size: 9px; color: var(--color-text-muted); text-transform: uppercase;">
                        <th style="padding: 4px 8px; text-align: center;">Lap #</th>
                        <th style="padding: 4px 8px; text-align: right;">Distance</th>
                        <th style="padding: 4px 8px; text-align: right;">Duration</th>
                        <th style="padding: 4px 8px; text-align: right;">Pace</th>
                        <th style="padding: 4px 8px; text-align: right;">Avg HR</th>
                        <th style="padding: 4px 8px; text-align: center;">Intensity</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml}
                </tbody>
            </table>
        </div>
    `;
};

FrejaUIController.prototype.loadActivityLaps = async function (activityId, targetContainer) {
    if (!activityId || !targetContainer) return;
    try {
        const res = await fetch(`/api/garmin/activities/${activityId}/laps`);
        if (!res.ok) {
            targetContainer.innerHTML = '';
            return;
        }
        const laps = await res.json();
        targetContainer.innerHTML = this.renderActivityLapsTable(laps);
    } catch (e) {
        console.warn(`[LAPS] Error loading laps for activity ${activityId}:`, e);
        targetContainer.innerHTML = '';
    }
};

FrejaUIController.prototype.loadGarminBenchmarksUI = async function () {
    const containers = document.querySelectorAll('#garmin-benchmarks-modal-container, .garmin-benchmarks-container');
    if (containers.length === 0) return;

    try {
        const res = await fetch('/api/garmin/benchmarks');
        if (!res.ok) {
            containers.forEach(c => c.style.display = 'none');
            return;
        }
        const data = await res.json();
        if (!data || typeof data !== 'object' || Object.keys(data).length === 0) {
            containers.forEach(c => c.style.display = 'none');
            return;
        }

        const items = [];

        // Threshold (combine pace and HR if present)
        const paceObj = data.lactate_threshold_pace;
        const hrObj = data.lactate_threshold_hr;
        if (paceObj || hrObj) {
            const paceStr = paceObj && paceObj.value ? `${paceObj.value} ${paceObj.unit || 'min/km'}` : null;
            const hrStr = hrObj && hrObj.value ? `${hrObj.value} ${hrObj.unit || 'bpm'}` : null;
            const combined = [paceStr, hrStr].filter(Boolean).join(' · ');
            if (combined) {
                items.push(`
                    <div style="background: rgba(0, 242, 254, 0.05); border: 1px solid rgba(0, 242, 254, 0.2); border-radius: 4px; padding: 6px 10px; display: flex; flex-direction: column; gap: 2px;">
                        <span style="font-size: 9px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px;">THRESHOLD</span>
                        <span style="font-size: 13px; font-weight: bold; color: var(--color-text-bright); font-family: var(--font-mono);">${this.escapeHTML(combined)}</span>
                    </div>
                `);
            }
        }

        // Endurance score
        if (data.endurance_score && data.endurance_score.value) {
            const obj = data.endurance_score;
            items.push(`
                <div style="background: rgba(0, 242, 254, 0.05); border: 1px solid rgba(0, 242, 254, 0.2); border-radius: 4px; padding: 6px 10px; display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px;">ENDURANCE SCORE</span>
                    <span style="font-size: 13px; font-weight: bold; color: var(--color-text-bright); font-family: var(--font-mono);">${this.escapeHTML(String(obj.value))} ${this.escapeHTML(obj.unit || '')}</span>
                </div>
            `);
        }

        // Hill score
        if (data.hill_score && data.hill_score.value) {
            const obj = data.hill_score;
            items.push(`
                <div style="background: rgba(0, 242, 254, 0.05); border: 1px solid rgba(0, 242, 254, 0.2); border-radius: 4px; padding: 6px 10px; display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px;">HILL SCORE</span>
                    <span style="font-size: 13px; font-weight: bold; color: var(--color-text-bright); font-family: var(--font-mono);">${this.escapeHTML(String(obj.value))} ${this.escapeHTML(obj.unit || '')}</span>
                </div>
            `);
        }

        // Fitness age
        if (data.fitness_age && data.fitness_age.value) {
            const obj = data.fitness_age;
            items.push(`
                <div style="background: rgba(0, 242, 254, 0.05); border: 1px solid rgba(0, 242, 254, 0.2); border-radius: 4px; padding: 6px 10px; display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px;">FITNESS AGE</span>
                    <span style="font-size: 13px; font-weight: bold; color: var(--color-text-bright); font-family: var(--font-mono);">${this.escapeHTML(String(obj.value))} ${this.escapeHTML(obj.unit || 'år')}</span>
                </div>
            `);
        }

        // Helper: format seconds into human-readable Swedish duration (hours, minutes, seconds)
        const formatDurationSec = (sec) => {
            if (sec === null || sec === undefined || isNaN(sec) || Number(sec) <= 0) return '-';
            const totalSec = Math.round(Number(sec));
            const h = Math.floor(totalSec / 3600);
            const m = Math.floor((totalSec % 3600) / 60);
            const s = totalSec % 60;
            if (h > 0) {
                return `${h} tim ${m} min ${s > 0 ? `${s} sek` : ''}`.trim();
            } else if (m > 0) {
                return `${m} min ${s > 0 ? `${s} sek` : ''}`.trim();
            }
            return `${s} sek`;
        };

        const garminPRNames = {
            1: '1 km',
            2: '1 engelsk mil (1.6 km)',
            3: '5 km',
            4: '10 km',
            5: 'Halvmaraton',
            6: 'Maraton',
            7: 'Längsta löppass',
            8: 'Längsta cykelpass',
            9: 'Mest stigning (cykel)',
            10: '40 km cykling',
            11: '100 km cykling',
            12: '100 engelska mil cykling',
            13: 'Längsta simning',
            14: '100 m simning',
            15: '1000 m simning',
            16: '100 m sprint'
        };

        // Render generic JSON keys (race_predictions_json, personal_records_json, running_tolerance_latest_json, etc.)
        const jsonBlocks = [];

        for (const [key, obj] of Object.entries(data)) {
            if (key.endsWith('_json') && obj && obj.value) {
                let parsed = null;
                try {
                    parsed = typeof obj.value === 'string' ? JSON.parse(obj.value) : obj.value;
                } catch (e) {
                    parsed = obj.value;
                }

                if (!parsed) continue;

                if (key === 'race_predictions_json' && typeof parsed === 'object') {
                    // Race predictions grid
                    const predCards = [];
                    const predLabels = {
                        'time5K': '5 KM',
                        'time10K': '10 KM',
                        'timeHalfMarathon': 'HALVMARATON',
                        'timeMarathon': 'MARATON'
                    };

                    for (const [pKey, label] of Object.entries(predLabels)) {
                        if (parsed[pKey]) {
                            predCards.push(`
                                <div class="trend-metric-card" style="padding: 8px 10px; background: rgba(0, 242, 254, 0.03); border: 1px solid rgba(0, 242, 254, 0.15); border-radius: 4px; display: flex; flex-direction: column; gap: 4px;">
                                    <span style="font-size: 9px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px;"><i class="fa-solid fa-flag-checkered" style="margin-right: 4px;"></i>${label} PREDIKTION</span>
                                    <span style="font-size: 14px; font-weight: bold; color: var(--color-primary); font-family: var(--font-mono);">${formatDurationSec(parsed[pKey])}</span>
                                </div>
                            `);
                        }
                    }

                    if (predCards.length > 0) {
                        jsonBlocks.push(`
                            <div style="background: rgba(0, 0, 0, 0.2); border: 1px solid var(--color-border); border-radius: 4px; padding: 10px; margin-top: 10px;">
                                <div style="font-size: 10px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px; margin-bottom: 8px; font-weight: bold;">
                                    <i class="fa-solid fa-stopwatch"></i> ROPROGNOSER (RACE PREDICTIONS)
                                </div>
                                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px;">
                                    ${predCards.join('')}
                                </div>
                            </div>
                        `);
                    }
                } else if (key === 'personal_records_json' && Array.isArray(parsed)) {
                    // Personal Records Grid
                    const prCards = parsed.map(item => {
                        const typeId = item.typeId || item.type_id;
                        const labelName = (garminPRNames[typeId] || item.prTypeLabelKey || item.activityName || `Rekord #${typeId || item.id}`).toUpperCase();
                        
                        let valFormatted = '-';
                        if (typeId === 7 || typeId === 8 || (item.value > 10000 && item.activityType === 'running')) {
                            valFormatted = `${(Number(item.value) / 1000).toFixed(2)} km`;
                        } else {
                            valFormatted = formatDurationSec(item.value);
                        }

                        let dateStr = '';
                        const rawDate = item.actStartDateTimeInGMTFormatted || item.activityStartDateTimeLocalFormatted || item.activityStartDateTimeGMTFormatted || '';
                        if (rawDate) {
                            dateStr = rawDate.split('T')[0] || rawDate.split(' ')[0] || '';
                        }

                        const activityName = item.activityName ? this.escapeHTML(item.activityName) : '';

                        return `
                            <div class="trend-metric-card" style="padding: 8px 10px; background: rgba(0, 0, 0, 0.25); border: 1px solid var(--color-border); border-radius: 4px; display: flex; flex-direction: column; gap: 4px;">
                                <div style="display: flex; justify-content: space-between; align-items: center; gap: 6px;">
                                    <span style="font-size: 9px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;"><i class="fa-solid fa-trophy" style="margin-right: 4px; color: #ffb020;"></i>${this.escapeHTML(labelName)}</span>
                                    ${dateStr ? `<span style="font-size: 9px; color: var(--color-text-muted); font-family: var(--font-mono); white-space: nowrap;">${this.escapeHTML(dateStr)}</span>` : ''}
                                </div>
                                <div style="font-size: 14px; font-weight: bold; color: var(--color-text-bright); font-family: var(--font-mono);">${valFormatted}</div>
                                ${activityName ? `<div style="font-size: 9px; color: var(--color-text-muted); font-family: var(--font-sans); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${activityName}</div>` : ''}
                            </div>
                        `;
                    });

                    if (prCards.length > 0) {
                        jsonBlocks.push(`
                            <div style="background: rgba(0, 0, 0, 0.2); border: 1px solid var(--color-border); border-radius: 4px; padding: 10px; margin-top: 10px;">
                                <div style="font-size: 10px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px; margin-bottom: 8px; font-weight: bold;">
                                    <i class="fa-solid fa-award"></i> PERSONLIGA REKORD (PERSONAL RECORDS)
                                </div>
                                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px;">
                                    ${prCards.join('')}
                                </div>
                            </div>
                        `);
                    }
                } else {
                    // Generic fallback for any other JSON object
                    const title = key.replace('_json', '').toUpperCase().replace(/_/g, ' ');
                    let contentHtml = '';
                    if (typeof parsed === 'object' && parsed !== null) {
                        const kvList = Object.entries(parsed).map(([k, v]) => {
                            let displayVal = typeof v === 'object' ? JSON.stringify(v) : String(v);
                            if (typeof v === 'number' && v > 60 && (k.toLowerCase().includes('time') || k.toLowerCase().includes('duration'))) {
                                displayVal = formatDurationSec(v);
                            }
                            return `<div style="background: rgba(0, 0, 0, 0.3); padding: 4px 8px; border-radius: 3px; border: 1px solid var(--color-border); display: flex; justify-content: space-between; font-size: 10px; font-family: var(--font-mono);">
                                <span style="color: var(--color-text-muted);">${this.escapeHTML(k)}:</span>
                                <span style="color: var(--color-primary); font-weight: bold;">${this.escapeHTML(displayVal)}</span>
                            </div>`;
                        }).join('');
                        contentHtml = `<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 6px;">${kvList}</div>`;
                    } else {
                        contentHtml = `<span style="font-size: 11px; font-family: var(--font-mono); color: var(--color-text-bright);">${this.escapeHTML(String(parsed))}</span>`;
                    }

                    jsonBlocks.push(`
                        <div style="background: rgba(0, 0, 0, 0.2); border: 1px solid var(--color-border); border-radius: 4px; padding: 10px; margin-top: 10px;">
                            <div style="font-size: 10px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px; margin-bottom: 8px;">${title}</div>
                            ${contentHtml}
                        </div>
                    `);
                }
            }
        }

        if (items.length === 0 && jsonBlocks.length === 0) {
            containers.forEach(c => c.style.display = 'none');
            return;
        }

        containers.forEach(c => {
            c.style.display = 'block';
            c.innerHTML = `
                <div class="dashboard-card-box" style="padding: 12px; background: rgba(0, 242, 254, 0.02); border: 1px solid rgba(0, 242, 254, 0.15); border-radius: 6px;">
                    <div style="font-size: 10px; color: var(--color-primary); font-family: var(--font-display); letter-spacing: 0.5px; margin-bottom: 10px; font-weight: bold;">
                        <i class="fa-solid fa-gauge-high"></i> GARMIN BENCHMARKS & REKORD
                    </div>
                    ${items.length > 0 ? `<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px;">${items.join('')}</div>` : ''}
                    ${jsonBlocks.join('')}
                </div>
            `;
        });
    } catch (e) {
        console.warn('[BENCHMARKS] Error loading Garmin benchmarks:', e);
        containers.forEach(c => c.style.display = 'none');
    }
};

// --- Trend & adherence charts (Issue #36) ------------------------------------

// Builds a self-contained SVG sparkline for one metric. No chart library is loaded in
// the HUD, so the geometry is computed here: the viewBox is stretched to the card width
// (preserveAspectRatio="none") and strokes opt out of that scaling via vector-effect,
// which keeps line weights even at any panel size.
FrejaUIController.prototype.buildTrendSparkline = function (points, options) {
    const opts = options || {};
    const W = 300, H = 60, PAD = 4;
    const values = points.map(p => p.value);
    let min = Math.min.apply(null, values);
    let max = Math.max.apply(null, values);
    if (opts.baseline !== null && opts.baseline !== undefined && !isNaN(opts.baseline)) {
        min = Math.min(min, opts.baseline);
        max = Math.max(max, opts.baseline);
    }
    // A flat series would divide by zero; give it a little headroom instead.
    if (max === min) { max += 1; min -= 1; }

    const x = i => PAD + (i * (W - 2 * PAD)) / Math.max(1, points.length - 1);
    const y = v => H - PAD - ((v - min) / (max - min)) * (H - 2 * PAD);

    const line = points.map((p, i) => `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ');
    const area = `${PAD},${H - PAD} ${line} ${x(points.length - 1).toFixed(1)},${H - PAD}`;
    const color = opts.color || 'var(--color-primary)';

    let baselineLine = '';
    if (opts.baseline !== null && opts.baseline !== undefined && !isNaN(opts.baseline)) {
        const by = y(opts.baseline).toFixed(1);
        baselineLine = `<line x1="${PAD}" y1="${by}" x2="${W - PAD}" y2="${by}" stroke="var(--color-text-muted)" stroke-width="1" stroke-dasharray="3 3" vector-effect="non-scaling-stroke" opacity="0.7"></line>`;
    }

    const lastX = x(points.length - 1).toFixed(1);
    const lastY = y(points[points.length - 1].value).toFixed(1);

    return `
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="width: 100%; height: ${H}px; display: block; overflow: visible;">
            <polygon points="${area}" fill="${color}" opacity="0.12"></polygon>
            ${baselineLine}
            <polyline points="${line}" fill="none" stroke="${color}" stroke-width="1.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"></polyline>
            <circle cx="${lastX}" cy="${lastY}" r="2.5" fill="${color}" vector-effect="non-scaling-stroke"></circle>
        </svg>
    `;
};

FrejaUIController.prototype.loadGarminDashboardUI = async function () {
    this.updateGarminStatusUI();
    this.loadGarminBenchmarksUI();
    const garminList = document.getElementById('garmin-list');
    if (!garminList) return;

    // Set date input default to today if empty
    const dateInput = document.getElementById('garmin-input-date');
    if (dateInput && !dateInput.value) {
        const today = new Date().toISOString().split('T')[0];
        dateInput.value = today;
    }

    garminList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Loading history...</div>';

    try {
        const res = await fetch('/api/garmin/data?days=10');
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);

        const logs = await res.json();
        const cardContainers = document.querySelectorAll('#garmin-hud-cards, #garmin-hud-cards-overview, .garmin-hud-cards-container');

        if (logs.length === 0) {
            garminList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO HEALTH LOGS FOUND]</div>';
            cardContainers.forEach(container => container.innerHTML = '');
            return;
        }

        // Render summary HUD cards (Body Battery & Training Readiness)
        if (cardContainers.length > 0) {
            const latestEntry = logs.find(l => (l.body_battery !== null && l.body_battery !== undefined) || (l.training_readiness !== null && l.training_readiness !== undefined)) || logs[0];

            let cardsHtml = '';
            // Body Battery Card
            if (latestEntry && latestEntry.body_battery !== null && latestEntry.body_battery !== undefined) {
                cardsHtml += `
                    <div class="trend-metric-card" style="padding: 10px; display: flex; flex-direction: column; gap: 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--color-border); border-radius: 4px;">
                        <div style="display: flex; justify-content: space-between; align-items: center;">
                            <span style="font-size: 9px; color: var(--color-text-muted); font-family: var(--font-display); letter-spacing: 0.5px;"><i class="fa-solid fa-battery-three-quarters" style="color: var(--color-primary); margin-right: 4px;"></i>BODY BATTERY</span>
                            <span style="font-size: 9px; color: var(--color-text-muted); font-family: var(--font-mono);">${latestEntry.date}</span>
                        </div>
                        <div style="display: flex; align-items: baseline; gap: 4px;">
                            <span style="font-size: 20px; font-weight: bold; color: var(--color-primary); font-family: var(--font-mono);">${latestEntry.body_battery}</span>
                            <span style="font-size: 10px; color: var(--color-text-muted); font-family: var(--font-mono);">/ 100</span>
                        </div>
                    </div>
                `;
            }

            // Training Readiness Card
            if (latestEntry && latestEntry.training_readiness !== null && latestEntry.training_readiness !== undefined) {
                const lvl = (latestEntry.training_readiness_level || '').toUpperCase();
                let badgeColor = 'var(--color-primary)';
                if (lvl === 'PRIME') badgeColor = '#30d158';
                else if (lvl === 'HIGH') badgeColor = '#00f2fe';
                else if (lvl === 'MODERATE') badgeColor = '#ffb020';
                else if (lvl === 'LOW') badgeColor = '#ff3b30';

                const badgeHtml = lvl ? `<span style="font-size: 9px; font-family: var(--font-mono); background: rgba(255,255,255,0.06); border: 1px solid ${badgeColor}; color: ${badgeColor}; padding: 1px 6px; border-radius: 3px; text-transform: uppercase;">${lvl}</span>` : '';
                const feedbackHtml = latestEntry.training_readiness_feedback ? `<div style="font-size: 10px; color: var(--color-text-muted); font-family: var(--font-sans); line-height: 1.3;">${this.escapeHTML(latestEntry.training_readiness_feedback)}</div>` : '';

                cardsHtml += `
                    <div class="trend-metric-card" style="padding: 10px; display: flex; flex-direction: column; gap: 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--color-border); border-radius: 4px;">
                        <div style="display: flex; justify-content: space-between; align-items: center;">
                            <span style="font-size: 9px; color: var(--color-text-muted); font-family: var(--font-display); letter-spacing: 0.5px;"><i class="fa-solid fa-bolt" style="color: ${badgeColor}; margin-right: 4px;"></i>TRAINING READINESS</span>
                            ${badgeHtml}
                        </div>
                        <div style="display: flex; align-items: baseline; gap: 4px;">
                            <span style="font-size: 20px; font-weight: bold; color: ${badgeColor}; font-family: var(--font-mono);">${latestEntry.training_readiness}</span>
                            <span style="font-size: 10px; color: var(--color-text-muted); font-family: var(--font-mono);">/ 100</span>
                        </div>
                        ${feedbackHtml}
                    </div>
                `;
            }

            cardContainers.forEach(container => { container.innerHTML = cardsHtml; });
        }

        garminList.innerHTML = "";
        logs.forEach(log => {
            const item = document.createElement('div');
            item.className = "garmin-log-item";
            item.style.display = "flex";
            item.style.justifyContent = "space-between";
            item.style.alignItems = "center";
            item.style.padding = "8px";
            item.style.borderBottom = "1px solid rgba(0, 242, 254, 0.08)";
            item.style.fontSize = "11px";
            item.style.fontFamily = "var(--font-mono)";

            // "Ingen" is the Swedish placeholder the backend substitutes for a null workout_type.
            const workoutInfo = log.workout_type && log.workout_type !== "Ingen"
                ? ` | ${this.escapeHTML(log.workout_type)} (${log.workout_duration}m)`
                : "";
            const bbInfo = log.body_battery ? ` | BB: ${log.body_battery}` : "";
            const hrvInfo = log.hrv ? ` | HRV: ${log.hrv}ms` : "";
            const trInfo = (log.training_readiness !== null && log.training_readiness !== undefined) ? ` | Readiness: ${log.training_readiness}` : "";

            // A day the watch recorded nothing stores NULL rather than 0, so render it as a
            // dash. Printing the raw value would show "null steps"; printing 0 would claim
            // the user genuinely took no steps.
            const metric = (value) => (value === null || value === undefined ? "–" : value);

            item.innerHTML = `
                <div style="flex: 1; color: var(--color-text-bright);">
                    <span style="color: var(--color-primary);">${log.date}</span>: ${metric(log.steps)} steps | ${metric(log.sleep_hours)}h sleep | ${metric(log.resting_hr)} bpm | ${metric(log.active_calories)} kcal${workoutInfo}${bbInfo}${hrvInfo}${trInfo}
                <button class="garmin-delete-btn" data-date="${log.date}" title="Delete log" aria-label="Delete log" style="background: transparent; border: none; color: #ff3b30; cursor: pointer; padding: 2px 6px;">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            const delBtn = item.querySelector('.garmin-delete-btn');
            delBtn.addEventListener('click', async () => {
                soundSynth.playClick();
                const dateVal = delBtn.getAttribute('data-date');
                item.style.opacity = '0.5';
                try {
                    const delRes = await fetch(`/api/garmin/delete?date=${dateVal}`, { method: 'DELETE' });
                    const delData = await delRes.json();
                    if (delRes.ok && delData.status === 'success') {
                        this.writeLog(`GARMIN LOG FOR ${dateVal} PURGED`, "sys");
                        item.remove();
                        if (garminList.children.length === 0) {
                            garminList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO HEALTH LOGS FOUND]</div>';
                        }
                    } else {
                        throw new Error(delData.message || "Failed deleting");
                    }
                } catch (err) {
                    item.style.opacity = '1';
                    this.writeLog(`GARMIN DELETE ERROR: ${err.message}`, "err");
                    soundSynth.playError();
                }
            });

            garminList.appendChild(item);
        });
    } catch (err) {
        console.error("[GARMIN] UI load error:", err);
        garminList.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[ERROR LOADING HISTORY]</div>';
    }
};

FrejaUIController.prototype.loadStravaDashboardUI = async function () {
    const stravaList = document.getElementById('strava-list');
    if (!stravaList) return;

    // Set date input default to today if empty
    const dateInput = document.getElementById('strava-input-date');
    if (dateInput && !dateInput.value) {
        const today = new Date().toISOString().split('T')[0];
        dateInput.value = today;
    }

    stravaList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Loading history...</div>';

    try {
        const res = await fetch('/api/strava/data?limit=15');
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);

        const logs = await res.json();
        if (logs.length === 0) {
            stravaList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO WORKOUTS FOUND]</div>';
            return;
        }

        stravaList.innerHTML = "";
        logs.forEach(log => {
            const item = document.createElement('div');
            item.className = "strava-log-item";
            item.style.display = "flex";
            item.style.justifyContent = "space-between";
            item.style.alignItems = "center";
            item.style.padding = "8px";
            item.style.borderBottom = "1px solid rgba(0, 242, 254, 0.08)";
            item.style.fontSize = "11px";
            item.style.fontFamily = "var(--font-mono)";

            const km = log.distance ? (log.distance / 1000).toFixed(2) + " km" : "0 km";
            const mins = log.moving_time ? Math.round(log.moving_time / 60) + " min" : "0 min";
            const hrInfo = log.average_heartrate ? ` | snittpuls: ${Math.round(log.average_heartrate)}` : "";
            const calInfo = log.calories ? ` | ${Math.round(log.calories)} kcal` : "";
            const elevInfo = log.total_elevation_gain ? ` | +${Math.round(log.total_elevation_gain)}m` : "";
            const speedInfo = log.formatted_speed ? ` | ${log.formatted_speed}` : "";

            item.innerHTML = `
                <div style="flex: 1; color: var(--color-text-bright);">
                    <span style="color: var(--color-primary);">${this.escapeHTML(log.date)}</span>: <strong style="color: var(--color-accent);">${this.escapeHTML(log.type)}</strong> - ${this.escapeHTML(log.name)} (${km} | ${mins}${speedInfo}${elevInfo}${hrInfo}${calInfo})
                </div>
                <button class="strava-delete-btn" data-id="${log.id}" title="Delete activity" aria-label="Delete activity" style="background: transparent; border: none; color: #ff3b30; cursor: pointer; padding: 2px 6px;">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            const delBtn = item.querySelector('.strava-delete-btn');
            delBtn.addEventListener('click', async () => {
                soundSynth.playClick();
                const idVal = delBtn.getAttribute('data-id');
                item.style.opacity = '0.5';
                try {
                    const delRes = await fetch(`/api/strava/delete?id=${idVal}`, { method: 'DELETE' });
                    const delData = await delRes.json();
                    if (delRes.ok && delData.status === 'success') {
                        this.writeLog(`STRAVA LOG FOR ID ${idVal} PURGED`, "sys");
                        item.remove();
                        if (stravaList.children.length === 0) {
                            stravaList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO WORKOUTS FOUND]</div>';
                        }
                    } else {
                        throw new Error(delData.message || "Failed deleting");
                    }
                } catch (err) {
                    item.style.opacity = '1';
                    this.writeLog(`STRAVA DELETE ERROR: ${err.message}`, "err");
                    soundSynth.playError();
                }
            });

            stravaList.appendChild(item);
        });
    } catch (err) {
        console.error("[STRAVA] UI load error:", err);
        stravaList.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[ERROR LOADING HISTORY]</div>';
    }
};

FrejaUIController.prototype.loadWithingsDashboardUI = async function () {
    const withingsList = document.getElementById('withings-list');
    if (!withingsList) return;

    // Set date input default to today if empty
    const dateInput = document.getElementById('withings-input-date');
    if (dateInput && !dateInput.value) {
        const today = new Date().toISOString().split('T')[0];
        dateInput.value = today;
    }

    withingsList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Loading measurements...</div>';

    try {
        const res = await fetch('/api/withings/data?days=15');
        if (!res.ok) throw new Error(`HTTP error ${res.status}`);

        const logs = await res.json();
        if (logs.length === 0) {
            withingsList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO MEASUREMENTS FOUND]</div>';
            return;
        }

        withingsList.innerHTML = "";
        logs.forEach(log => {
            const item = document.createElement('div');
            item.className = "withings-log-item";
            item.style.display = "flex";
            item.style.justifyContent = "space-between";
            item.style.alignItems = "center";
            item.style.padding = "8px";
            item.style.borderBottom = "1px solid rgba(0, 242, 254, 0.08)";
            item.style.fontSize = "11px";
            item.style.fontFamily = "var(--font-mono)";

            const weight = log.weight ? `${log.weight} kg` : "N/A";
            const fat = log.fat_ratio ? ` | fett: ${log.fat_ratio}%` : "";
            const bone = log.bone_mass ? ` | benmassa: ${log.bone_mass} kg` : "";
            const pulse = log.heart_pulse ? ` | puls: ${log.heart_pulse} BPM` : "";

            item.innerHTML = `
                <div style="flex: 1; color: var(--color-text-bright);">
                    <span style="color: var(--color-primary);">${log.date}</span>: <strong style="color: var(--color-accent);">Measurement</strong> - ${weight}${fat}${bone}${pulse}
                </div>
                <button class="withings-delete-btn" data-date="${log.date}" title="Delete measurement" aria-label="Delete measurement" style="background: transparent; border: none; color: #ff3b30; cursor: pointer; padding: 2px 6px;">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            const delBtn = item.querySelector('.withings-delete-btn');
            delBtn.addEventListener('click', async () => {
                soundSynth.playClick();
                const dateVal = delBtn.getAttribute('data-date');
                item.style.opacity = '0.5';
                try {
                    const delRes = await fetch(`/api/withings/delete?date=${dateVal}`, { method: 'DELETE' });
                    const delData = await delRes.json();
                    if (delRes.ok && delData.status === 'success') {
                        this.writeLog(`WITHINGS LOG FOR DATE ${dateVal} PURGED`, "sys");
                        item.remove();
                        if (withingsList.children.length === 0) {
                            withingsList.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[NO MEASUREMENTS FOUND]</div>';
                        }
                    } else {
                        throw new Error(delData.message || "Failed deleting");
                    }
                } catch (err) {
                    item.style.opacity = '1';
                    this.writeLog(`WITHINGS DELETE ERROR: ${err.message}`, "err");
                    soundSynth.playError();
                }
            });

            withingsList.appendChild(item);
        });
    } catch (err) {
        console.error("[WITHINGS] UI load error:", err);
        withingsList.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[ERROR LOADING HISTORY]</div>';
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

                    if (provider === 'garmin') self.loadGarminDashboardUI();
                    if (provider === 'strava') self.loadStravaDashboardUI();
                    if (provider === 'withings') self.loadWithingsDashboardUI();
                    if (provider === 'google_calendar') self.loadGoogleCalendarDashboardUI();
                    if (provider === 'rouvy') self.loadRouvyDashboardUI();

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

                    if (state === 'auth_required') {
                        self.writeLog(`GARMIN AUTH EXPIRED: Garmin-inloggningen har gått ut — logga in igen`, "err");
                    } else if (state === 'rate_limited') {
                        self.writeLog(`GARMIN RATE LIMITED: Garmin begränsar just nu — försök igen om en stund`, "warn");
                    } else {
                        self.writeLog(`${provider.toUpperCase()} SYNC ERROR: ${error}`, "err");
                    }
                    soundSynth.playError();

                    if (provider === 'garmin') self.updateGarminStatusUI();
                }
            }
        } catch (err) {
            console.error(`Error polling sync status for ${provider}:`, err);
        }
    }, 2000);
};

FrejaUIController.prototype.updateGarminStatusUI = async function () {
    const banner = document.getElementById('garmin-status-banner');
    if (!banner) return;

    try {
        const [credRes, syncRes] = await Promise.all([
            fetch('/api/garmin/credentials').catch(() => null),
            fetch('/api/sync/status').catch(() => null)
        ]);

        let staleWarning = false;
        let tokenAgeDays = null;
        if (credRes && credRes.ok) {
            const credData = await credRes.json();
            staleWarning = credData.token_stale_warning || false;
            tokenAgeDays = credData.token_age_days;
        }

        let syncState = 'idle';
        let syncError = '';
        if (syncRes && syncRes.ok) {
            const syncData = await syncRes.json();
            syncState = (syncData.states && syncData.states.garmin) || 'idle';
            syncError = (syncData.errors && syncData.errors.garmin) || '';
        }

        let bannerHtml = '';

        // 1. Token-age warning banner (Issue #181)
        if (staleWarning) {
            bannerHtml += `
                <div id="garmin-token-age-banner" style="background: rgba(255, 176, 32, 0.12); border: 1px solid #ffb020; color: #ffb020; padding: 8px 12px; border-radius: 4px; margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 11px;">
                    <div>
                        <i class="fa-solid fa-triangle-exclamation"></i> <strong>Varning for gammal session:</strong> Garmin-token är ${tokenAgeDays || ''} dagar gammal (närmar sig 6 månader).
                    </div>
                    <button id="btn-garmin-reauth-banner" class="hud-btn btn-secondary" style="height: 26px; font-size: 10px; padding: 0 8px; border-color: #ffb020; color: #ffb020; flex-shrink: 0;"><i class="fa-solid fa-key"></i> Logga in igen</button>
                </div>
            `;
        }

        // 2. Classified sync status messages
        if (syncState === 'auth_required') {
            bannerHtml += `
                <div id="garmin-auth-required-banner" style="background: rgba(255, 59, 48, 0.15); border: 1px solid #ff3b30; color: #ff6b6b; padding: 10px 12px; border-radius: 4px; display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 11px;">
                    <div>
                        <i class="fa-solid fa-lock" style="margin-right: 6px;"></i> <strong>Garmin-inloggningen har gått ut — logga in igen</strong>
                    </div>
                    <button id="btn-garmin-reauth" class="hud-btn btn-primary" style="height: 28px; font-size: 11px; padding: 0 12px; background: #ff3b30; border-color: #ff3b30; color: #fff; flex-shrink: 0;">
                        <i class="fa-solid fa-right-to-bracket"></i> Logga in igen
                    </button>
                </div>
            `;
        } else if (syncState === 'rate_limited') {
            bannerHtml += `
                <div id="garmin-rate-limited-banner" style="background: rgba(255, 176, 32, 0.15); border: 1px solid #ffb020; color: #ffc107; padding: 10px 12px; border-radius: 4px; display: flex; align-items: center; gap: 8px; font-size: 11px;">
                    <i class="fa-solid fa-gauge-high"></i> <strong>Garmin begränsar just nu — försök igen om en stund</strong>
                </div>
            `;
        } else if (syncState === 'error' && syncError) {
            bannerHtml += `
                <div id="garmin-generic-error-banner" style="background: rgba(255, 59, 48, 0.1); border: 1px solid rgba(255, 59, 48, 0.3); color: #ff6b6b; padding: 8px 12px; border-radius: 4px; display: flex; align-items: center; gap: 8px; font-size: 11px;">
                    <i class="fa-solid fa-circle-exclamation"></i> Garmin synkfel: ${this.escapeHTML(syncError)}
                </div>
            `;
        }

        if (bannerHtml) {
            banner.innerHTML = bannerHtml;
            banner.style.display = 'block';

            const self = this;
            const wireReauthBtn = (btnId) => {
                const btn = document.getElementById(btnId);
                if (btn) {
                    btn.addEventListener('click', async () => {
                        soundSynth.playClick();
                        btn.disabled = true;
                        btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Loggar in...`;
                        try {
                            const reauthRes = await fetch('/api/garmin/reauth', { method: 'POST' });
                            const reauthData = await reauthRes.json();
                            if (reauthRes.ok) {
                                self.writeLog("GARMIN RE-AUTH SUCCESSFUL", "sys");
                                soundSynth.playNotify();
                                self.updateGarminStatusUI();
                                self.loadGarminDashboardUI();
                            } else {
                                throw new Error(reauthData.detail || "Re-auth failed");
                            }
                        } catch (err) {
                            self.writeLog(`GARMIN RE-AUTH FAILED: ${err.message}`, "err");
                            soundSynth.playError();
                            alert(`Inloggning misslyckades: ${err.message}`);
                        } finally {
                            btn.disabled = false;
                        }
                    });
                }
            };
            wireReauthBtn('btn-garmin-reauth');
            wireReauthBtn('btn-garmin-reauth-banner');
        } else {
            banner.style.display = 'none';
            banner.innerHTML = '';
        }
    } catch (e) {
        console.error("[GARMIN] Status UI update error:", e);
    }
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

            item.innerHTML = `
                <span style="color: var(--color-primary); flex: 1;">${cred.domain}</span>
                <span style="color: var(--color-text-muted); margin-right: 10px;">${cred.username}</span>
                <button class="btn-delete-cred hud-btn-icon" data-clean="${cred.clean_domain}" style="height: 18px; width: 18px; font-size: 9px; line-height: 18px; display: inline-flex; justify-content: center; align-items: center; border-color: rgba(255, 59, 48, 0.3); color: #ff3b30;" title="Delete login">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            item.querySelector('.btn-delete-cred').addEventListener('click', async (e) => {
                const btn = e.currentTarget;
                const cleanDomain = btn.getAttribute('data-clean');
                if (confirm(`Delete the stored credentials for this domain?`)) {
                    soundSynth.playClick();
                    try {
                        const delRes = await fetch(`/api/learning/credentials/${cleanDomain}`, { method: "DELETE" });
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

            const sourcesMarkup = entry.sources.map(src => `<a href="${src.url}" target="_blank" style="color: var(--color-primary); text-decoration: underline; margin-right: 10px;">${src.title || src.url}</a>`).join(' ');

            card.innerHTML = `
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <h4 style="font-family: var(--font-display); font-size: 12px; color: var(--color-primary); margin: 0; text-transform: uppercase; letter-spacing: 0.5px;">${entry.topic}</h4>
                    <div style="display: flex; gap: 8px; align-items: center;">
                        <span style="font-family: var(--font-mono); font-size: 9px; color: var(--color-text-muted);">${entry.timestamp}</span>
                        <button class="btn-delete-knowledge hud-btn-icon" data-id="${entry.id}" style="height: 20px; width: 20px; font-size: 10px; border-color: rgba(255,59,48,0.3); color: #ff3b30;" title="Delete knowledge">
                            <i class="fa-solid fa-trash-can"></i>
                        </button>
                    </div>
                </div>
                <p style="font-family: var(--font-mono); font-size: 11px; margin: 0; line-height: 1.3; color: var(--color-text-muted);">${self.escapeHTML(entry.summary)}</p>
                
                <button class="btn-toggle-notes hud-btn btn-secondary" style="height: 22px; font-family: var(--font-display); font-size: 9px; padding: 0 8px; align-self: flex-start;">VISA DETALJERADE ANTECKNINGAR</button>
                
                <div class="detailed-notes-container" style="display: none; background: rgba(0,0,0,0.3); border: 1px solid rgba(255,255,255,0.05); padding: 10px; border-radius: 3px; font-family: var(--font-mono); font-size: 11px; line-height: 1.4; color: #eceff1; max-height: 250px; overflow-y: auto; margin-top: 5px;">
                    ${window.FrejaMarkdown ? window.FrejaMarkdown.parseMarkdown(entry.detailed_notes) : entry.detailed_notes}
                    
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


FrejaUIController.prototype.loadRouvyDashboardUI = async function () {
    const listEl = document.getElementById('rouvy-dash-list') || document.getElementById('rouvy-list');
    const ftpEl = document.getElementById('rouvy-dash-ftp') || document.getElementById('rouvy-val-ftp');
    const maxHrEl = document.getElementById('rouvy-dash-max-hr') || document.getElementById('rouvy-val-max-hr');
    const weightEl = document.getElementById('rouvy-dash-weight') || document.getElementById('rouvy-val-weight');

    if (listEl) {
        listEl.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Laddar Rouvy-pass...</div>';
    }

    try {
        const [profRes, actsRes] = await Promise.all([
            fetch('/api/rouvy/profile'),
            fetch('/api/rouvy/activities?limit=20')
        ]);

        if (profRes.ok) {
            const pData = await profRes.json();
            const prof = pData.profile || {};
            if (ftpEl) ftpEl.textContent = (prof.ftp ? `${prof.ftp} W` : '-- W');
            if (maxHrEl) maxHrEl.textContent = (prof.max_hr ? `${prof.max_hr} BPM` : '-- BPM');
            if (weightEl) {
                const w = prof.weight ? `${prof.weight} kg` : '-- kg';
                const h = prof.height ? `${prof.height} cm` : '-- cm';
                weightEl.textContent = `${w} / ${h}`;
            }
        }

        if (actsRes.ok && listEl) {
            const aData = await actsRes.json();
            const acts = aData.activities || [];
            if (acts.length === 0) {
                listEl.innerHTML = '<div style="color: var(--color-text-muted); text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">Inga sparade Rouvy-pass hittades. Tryck på Synkronisera Rouvy.</div>';
                return;
            }

            listEl.innerHTML = '';
            acts.forEach(act => {
                const item = document.createElement('div');
                item.style.cssText = "display: flex; flex-direction: column; gap: 4px; padding: 8px 10px; background: rgba(0, 240, 255, 0.03); border: 1px solid rgba(0, 240, 255, 0.1); border-radius: 4px; margin-bottom: 6px;";
                
                const title = act.title || 'Indoor Ride';
                const dateStr = act.date || '';
                const distKm = act.distance ? (act.distance > 100 ? (act.distance / 1000).toFixed(1) : act.distance.toFixed(1)) : '--';
                const durMin = act.duration ? Math.round(act.duration / 60) : '--';
                const avgW = act.avg_power ? `${Math.round(act.avg_power)}W` : '';
                const avgHr = act.avg_hr ? `${Math.round(act.avg_hr)} bpm` : '';

                item.innerHTML = `
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <span style="font-family: var(--font-display); font-size: 11px; color: var(--color-primary);"><i class="fa-solid fa-person-biking"></i> ${this.escapeHTML(title)}</span>
                        <span style="font-family: var(--font-mono); font-size: 10px; color: var(--color-text-muted);">${this.escapeHTML(dateStr)}</span>
                    </div>
                    <div style="display: flex; gap: 12px; font-family: var(--font-mono); font-size: 10px; color: var(--color-text-muted); margin-top: 2px;">
                        <span>📏 ${distKm} km</span>
                        <span>⏱️ ${durMin} min</span>
                        ${avgW ? `<span>⚡ ${avgW}</span>` : ''}
                        ${avgHr ? `<span>❤️ ${avgHr}</span>` : ''}
                    </div>
                `;
                listEl.appendChild(item);
            });
        }
    } catch (err) {
        console.error("Could not load Rouvy UI data:", err);
        if (listEl) {
            listEl.innerHTML = '<div style="color: #ff3b30; text-align: center; font-family: var(--font-mono); font-size: 11px; padding: 20px;">[FEL VID LÄSNING AV ROUVY-DATA]</div>';
        }
    }

    this.loadRouvyFtpGraphUI();
};

FrejaUIController.prototype.loadRouvyFtpGraphUI = async function () {
    const frontValEl = document.getElementById('frontpage-rouvy-ftp-val');
    const frontChartEl = document.getElementById('frontpage-rouvy-ftp-chart');
    const modalChartEl = document.getElementById('rouvy-modal-ftp-chart');
    const modalChangeEl = document.getElementById('rouvy-modal-ftp-change');

    if (!frontChartEl && !modalChartEl) return;

    try {
        const [histRes, profRes] = await Promise.all([
            fetch('/api/rouvy/ftp-history').catch(() => null),
            fetch('/api/rouvy/profile').catch(() => null)
        ]);

        let rawHistory = [];
        if (histRes && histRes.ok) {
            const data = await histRes.json();
            rawHistory = data.history || [];
        }

        let currentFtp = null;
        if (profRes && profRes.ok) {
            const pData = await profRes.json();
            if (pData && pData.profile && pData.profile.ftp) {
                currentFtp = pData.profile.ftp;
            }
        }

        const points = rawHistory
            .filter(item => item.date && item.ftp && item.ftp > 0)
            .map(item => ({ date: String(item.date).slice(5, 10), value: Number(item.ftp) }));

        if (points.length === 1) {
            points.unshift({ date: points[0].date, value: points[0].value });
        } else if (points.length === 0 && currentFtp) {
            const now = new Date();
            const prev = new Date(now.getTime() - 7 * 86400000);
            points.push({ date: prev.toISOString().slice(5, 10), value: currentFtp });
            points.push({ date: now.toISOString().slice(5, 10), value: currentFtp });
        }

        const latestFtp = points.length > 0 ? points[points.length - 1].value : (currentFtp || '--');
        const displayVal = typeof latestFtp === 'number' ? `${latestFtp} W` : '-- W';

        if (frontValEl) frontValEl.textContent = displayVal;

        if (points.length >= 2) {
            const svgChart = this.buildTrendSparkline(points, { color: '#ff6b00' });
            if (frontChartEl) frontChartEl.innerHTML = svgChart;
            if (modalChartEl) modalChartEl.innerHTML = svgChart;

            const firstFtp = points[0].value;
            const lastFtp = points[points.length - 1].value;
            const diff = lastFtp - firstFtp;
            if (modalChangeEl) {
                if (diff > 0) {
                    modalChangeEl.style.color = '#30d158';
                    modalChangeEl.textContent = `▲ +${diff} W`;
                } else if (diff < 0) {
                    modalChangeEl.style.color = '#ff9f0a';
                    modalChangeEl.textContent = `▼ ${diff} W`;
                } else {
                    modalChangeEl.style.color = 'var(--color-text-muted)';
                    modalChangeEl.textContent = `±0 W`;
                }
            }
        } else {
            const emptyMsg = `<div style="font-family: var(--font-mono); font-size: 10px; color: var(--color-text-muted); text-align: center; padding: 6px;">[INGEN FTP-DATA HITTAD]</div>`;
            if (frontChartEl) frontChartEl.innerHTML = emptyMsg;
            if (modalChartEl) modalChartEl.innerHTML = emptyMsg;
        }
    } catch (e) {
        console.error("Could not load Rouvy FTP Graph UI:", e);
    }
};
