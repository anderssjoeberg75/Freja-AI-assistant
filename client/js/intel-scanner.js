/**
 * F.R.E.J.A. - Neural Intel & Autonomous Action Scanner
 * 
 * Provides real-time visual telemetry of Freja's autonomous web searches,
 * tool executions, and browsing operations with a cybernetic radar interface,
 * live target acquisition blips, and interactive intelligence cards.
 */

(function () {
    'use strict';

    const esc = (value) => String(value ?? '')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

    class FrejaIntelScanner {
        constructor() {
            this.canvas = null;
            this.ctx = null;
            this.animId = null;
            this.isScanning = false;
            this.sweepAngle = 0;
            this.blips = [];
            this.activeTask = null;
            this.taskStartTime = 0;
            this.taskTimerId = null;
            this.history = [];
            this.autoOpen = localStorage.getItem("freja_intel_auto_open") !== "false";
            this.isFloating = localStorage.getItem("freja_intel_floating") === "true";
            this.activeTab = localStorage.getItem("freja_optics_active_tab") || "optics";
            this.initialized = false;
        }

        init() {
            if (this.initialized) return;
            this.initialized = true;

            this.canvas = document.getElementById('intel-radar-canvas');
            if (this.canvas) {
                this.ctx = this.canvas.getContext('2d');
                this.startRadarAnimation();
            }

            this.bindDomEvents();
            this.restoreState();

            console.log("[INTEL-SCANNER] Neural Intel Scanner subsystem initialized.");
        }

        bindDomEvents() {
            // Mode tabs: OPTICS vs INTEL MONITOR
            const tabOptics = document.getElementById('tab-optics');
            const tabIntel = document.getElementById('tab-intel');
            if (tabOptics) {
                tabOptics.addEventListener('click', () => this.switchTab('optics'));
            }
            if (tabIntel) {
                tabIntel.addEventListener('click', () => this.switchTab('intel'));
            }

            // Top navbar header shortcut button
            const btnNavIntel = document.getElementById('btn-intel-scanner');
            if (btnNavIntel) {
                btnNavIntel.addEventListener('click', () => {
                    this.switchTab('intel');
                    const panel = document.getElementById('panel-intel');
                    if (panel && panel.classList.contains('is-collapsed')) {
                        const btnToggle = document.getElementById('btn-toggle-intel');
                        if (btnToggle) btnToggle.click();
                    }
                    if (this.isFloating && panel) {
                        panel.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    }
                });
            }

            // Dock / Float pop-out button
            const btnDock = document.getElementById('btn-dock-intel');
            if (btnDock) {
                btnDock.addEventListener('click', (e) => {
                    e.stopPropagation();
                    this.toggleFloating();
                });
            }

            // Clear history button
            const btnClear = document.getElementById('btn-clear-intel');
            if (btnClear) {
                btnClear.addEventListener('click', (e) => {
                    e.stopPropagation();
                    this.clearHistory();
                });
            }

            // Auto-open toggle checkbox
            const chkAuto = document.getElementById('chk-auto-intel');
            if (chkAuto) {
                chkAuto.checked = this.autoOpen;
                chkAuto.addEventListener('change', () => {
                    this.autoOpen = chkAuto.checked;
                    localStorage.setItem("freja_intel_auto_open", chkAuto.checked);
                    try { soundSynth?.playClick?.(); } catch (_) {}
                });
            }

            // Manual web search input + button
            const inputManual = document.getElementById('intel-manual-input');
            const btnManualSearch = document.getElementById('btn-intel-search');
            const triggerManualSearch = () => {
                const query = (inputManual?.value || '').trim();
                if (!query) return;
                this.performSearch(query);
            };

            if (btnManualSearch) {
                btnManualSearch.addEventListener('click', triggerManualSearch);
            }
            if (inputManual) {
                inputManual.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter') {
                        e.preventDefault();
                        triggerManualSearch();
                    }
                });
            }
        }

        restoreState() {
            const panel = document.getElementById('panel-intel');
            if (panel && this.isFloating) {
                panel.classList.add('is-floating');
                const btnDock = document.getElementById('btn-dock-intel');
                if (btnDock) {
                    btnDock.innerHTML = '<i class="fa-solid fa-table-columns"></i>';
                    btnDock.setAttribute('title', 'Docka till HUD');
                }
            }
            this.switchTab(this.activeTab, false);
        }

        switchTab(tabName, persist = true) {
            this.activeTab = tabName;
            if (persist) localStorage.setItem("freja_optics_active_tab", tabName);

            const tabOptics = document.getElementById('tab-optics');
            const tabIntel = document.getElementById('tab-intel');
            const panelOptics = document.getElementById('panel-optics');
            const panelIntel = document.getElementById('panel-intel');

            if (tabOptics) tabOptics.classList.toggle('active', tabName === 'optics');
            if (tabIntel) tabIntel.classList.toggle('active', tabName === 'intel');

            if (panelOptics && panelIntel) {
                if (this.isFloating) {
                    panelOptics.style.display = '';
                    panelIntel.style.display = '';
                } else {
                    if (tabName === 'optics') {
                        panelOptics.style.display = '';
                        panelIntel.style.display = 'none';
                    } else {
                        panelOptics.style.display = 'none';
                        panelIntel.style.display = '';
                    }
                }
            }

            // Notify layout recalculation
            window.dispatchEvent(new Event('resize'));
        }

        toggleFloating() {
            const panel = document.getElementById('panel-intel');
            const btnDock = document.getElementById('btn-dock-intel');
            if (!panel) return;

            this.isFloating = !this.isFloating;
            localStorage.setItem("freja_intel_floating", this.isFloating);
            panel.classList.toggle('is-floating', this.isFloating);

            if (btnDock) {
                btnDock.innerHTML = this.isFloating
                    ? '<i class="fa-solid fa-table-columns"></i>'
                    : '<i class="fa-solid fa-up-right-from-square"></i>';
                btnDock.setAttribute('title', this.isFloating ? 'Docka till HUD' : 'Gör flytande');
            }

            this.switchTab(this.isFloating ? 'optics' : this.activeTab, false);
            try { soundSynth?.playClick?.(); } catch (_) {}
            window.dispatchEvent(new Event('resize'));
        }

        startRadarAnimation() {
            if (!this.canvas || !this.ctx) return;

            const render = () => {
                const ctx = this.ctx;
                const width = this.canvas.width;
                const height = this.canvas.height;
                const centerX = width / 2;
                const centerY = height / 2;
                const maxRadius = Math.min(centerX, centerY) - 10;

                // 1. Semi-transparent dark clearing to create faint phosphor trails
                ctx.fillStyle = 'rgba(3, 7, 18, 0.28)';
                ctx.fillRect(0, 0, width, height);

                // 2. Cybernetic background grid
                ctx.strokeStyle = 'rgba(0, 240, 255, 0.05)';
                ctx.lineWidth = 1;
                const gridSize = 20;
                for (let x = 0; x <= width; x += gridSize) {
                    ctx.beginPath();
                    ctx.moveTo(x, 0);
                    ctx.lineTo(x, height);
                    ctx.stroke();
                }
                for (let y = 0; y <= height; y += gridSize) {
                    ctx.beginPath();
                    ctx.moveTo(0, y);
                    ctx.lineTo(width, y);
                    ctx.stroke();
                }

                // 3. Concentric range rings
                const rings = [0.25, 0.5, 0.75, 1.0];
                rings.forEach((ratio, idx) => {
                    ctx.beginPath();
                    ctx.arc(centerX, centerY, maxRadius * ratio, 0, Math.PI * 2);
                    ctx.strokeStyle = idx === 3 ? 'rgba(0, 240, 255, 0.35)' : 'rgba(0, 240, 255, 0.12)';
                    ctx.lineWidth = idx === 3 ? 1.5 : 1;
                    ctx.setLineDash(idx === 1 || idx === 2 ? [3, 4] : []);
                    ctx.stroke();
                    ctx.setLineDash([]);
                });

                // 4. Crosshairs & 45-degree angle lines
                ctx.strokeStyle = 'rgba(0, 240, 255, 0.15)';
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(centerX - maxRadius, centerY);
                ctx.lineTo(centerX + maxRadius, centerY);
                ctx.moveTo(centerX, centerY - maxRadius);
                ctx.lineTo(centerX, centerY + maxRadius);
                ctx.stroke();

                // 5. Sweep beam
                const speed = this.isScanning ? 0.055 : 0.016;
                this.sweepAngle = (this.sweepAngle + speed) % (Math.PI * 2);

                const sweepGradient = ctx.createRadialGradient(centerX, centerY, 5, centerX, centerY, maxRadius);
                sweepGradient.addColorStop(0, this.isScanning ? 'rgba(0, 240, 255, 0.45)' : 'rgba(0, 240, 255, 0.2)');
                sweepGradient.addColorStop(1, 'rgba(0, 240, 255, 0)');

                ctx.save();
                ctx.beginPath();
                ctx.moveTo(centerX, centerY);
                ctx.arc(centerX, centerY, maxRadius, this.sweepAngle - 0.45, this.sweepAngle, false);
                ctx.closePath();
                ctx.fillStyle = sweepGradient;
                ctx.fill();

                // Leading bright sweep line
                ctx.beginPath();
                ctx.moveTo(centerX, centerY);
                ctx.lineTo(centerX + Math.cos(this.sweepAngle) * maxRadius, centerY + Math.sin(this.sweepAngle) * maxRadius);
                ctx.strokeStyle = this.isScanning ? '#00f0ff' : 'rgba(0, 240, 255, 0.7)';
                ctx.lineWidth = this.isScanning ? 2 : 1;
                ctx.shadowColor = '#00f0ff';
                ctx.shadowBlur = this.isScanning ? 10 : 4;
                ctx.stroke();
                ctx.restore();

                // 6. Draw blips (targets / search results / tools)
                this.blips.forEach((blip, index) => {
                    const bx = centerX + blip.relX * (maxRadius * 0.85);
                    const by = centerY + blip.relY * (maxRadius * 0.85);
                    const angleToBlip = (Math.atan2(by - centerY, bx - centerX) + Math.PI * 2) % (Math.PI * 2);

                    // Check if beam just passed over the blip
                    const diff = Math.abs(angleToBlip - this.sweepAngle);
                    if (diff < speed * 1.5 || Math.abs(diff - Math.PI * 2) < speed * 1.5) {
                        blip.intensity = 1.0;
                        blip.pulse = 1;
                    }

                    if (blip.intensity > 0.05) {
                        blip.intensity -= 0.008;
                    }

                    // Render blip dot
                    ctx.save();
                    ctx.beginPath();
                    ctx.arc(bx, by, blip.size || 3.5, 0, Math.PI * 2);
                    ctx.fillStyle = blip.color || `rgba(0, 240, 255, ${blip.intensity})`;
                    ctx.shadowColor = blip.color || '#00f0ff';
                    ctx.shadowBlur = 8 * blip.intensity;
                    ctx.fill();

                    // Expanding ping ring
                    if (blip.pulse && blip.pulse < 24) {
                        ctx.beginPath();
                        ctx.arc(bx, by, blip.pulse, 0, Math.PI * 2);
                        ctx.strokeStyle = `rgba(0, 240, 255, ${Math.max(0, 1 - blip.pulse / 24)})`;
                        ctx.lineWidth = 1;
                        ctx.stroke();
                        blip.pulse += 0.8;
                    }

                    // Blip small label
                    if (blip.label && blip.intensity > 0.3) {
                        ctx.font = '8px monospace';
                        ctx.fillStyle = `rgba(0, 240, 255, ${blip.intensity * 0.85})`;
                        ctx.fillText(blip.label.substring(0, 16), bx + 6, by - 4);
                    }
                    ctx.restore();
                });

                // 7. Corner telemetry readouts
                ctx.font = '9px monospace';
                ctx.fillStyle = 'rgba(0, 240, 255, 0.4)';
                ctx.fillText(`SWEEP: ${(this.sweepAngle * 57.2958).toFixed(0)}°`, 10, 16);
                ctx.fillText(this.isScanning ? 'NET: ACTIVE_SEARCH' : 'NET: IDLE_MONITOR', width - 110, 16);

                this.animId = requestAnimationFrame(render);
            };

            this.animId = requestAnimationFrame(render);
        }

        spawnBlipsForQuery(query, count = 4) {
            this.blips = [];
            for (let i = 0; i < count; i++) {
                const angle = Math.random() * Math.PI * 2;
                const distance = 0.25 + Math.random() * 0.65;
                this.blips.push({
                    relX: Math.cos(angle) * distance,
                    relY: Math.sin(angle) * distance,
                    label: `TARGET-0${i + 1}`,
                    intensity: 0.9,
                    pulse: 1,
                    size: 3 + Math.random() * 2,
                    color: i === 0 ? '#38ef7d' : '#00f0ff'
                });
            }
        }

        notifyToolStart(toolName, args = {}) {
            const query = args.query || args.prompt || args.topic || args.url || "";
            const isWeb = toolName === "google_search" || toolName === "run_web_agent" || toolName === "learn_topic";

            this.isScanning = true;
            this.taskStartTime = Date.now();
            this.activeTask = { toolName, query, status: 'running', startTime: this.taskStartTime };

            // Add simulated target blips on radar
            this.spawnBlipsForQuery(query, isWeb ? 5 : 3);

            // Update DOM
            const statusEl = document.getElementById('intel-scanner-status');
            const targetBadge = document.getElementById('intel-target-badge');
            const taskBox = document.getElementById('intel-active-task');
            const taskType = document.getElementById('intel-task-type');
            const taskQuery = document.getElementById('intel-task-query');
            const taskTime = document.getElementById('intel-task-time');
            const navDot = document.getElementById('intel-nav-dot');
            const liveBadge = document.getElementById('intel-live-badge');

            if (navDot) navDot.classList.add('active');
            if (liveBadge) liveBadge.classList.add('active');

            if (statusEl) {
                statusEl.textContent = isWeb ? `SCANNING WEB: "${query.substring(0, 24)}..."` : `EXECUTING: ${toolName}`;
                statusEl.classList.add('active');
            }

            if (targetBadge) {
                if (toolName === "google_search") {
                    targetBadge.innerHTML = '<i class="fa-brands fa-google"></i> GOOGLE WEB SEARCH';
                } else if (toolName === "run_web_agent") {
                    targetBadge.innerHTML = '<i class="fa-solid fa-compass"></i> BROWSER AGENT';
                } else {
                    // The tool name comes from the model; never let it into HTML unescaped (#143).
                    targetBadge.innerHTML = `<i class="fa-solid fa-microchip"></i> ${esc(String(toolName || '').toUpperCase())}`;
                }
            }

            if (taskBox) taskBox.style.display = 'block';
            if (taskType) taskType.textContent = toolName === "google_search" ? "GOOGLE WEB SEARCH" : String(toolName || '').toUpperCase();
            if (taskQuery) taskQuery.textContent = query ? `"${query}"` : "(No query specified)";

            // Start timer counter
            if (this.taskTimerId) clearInterval(this.taskTimerId);
            this.taskTimerId = setInterval(() => {
                if (taskTime && this.taskStartTime) {
                    const elapsed = ((Date.now() - this.taskStartTime) / 1000).toFixed(1);
                    taskTime.textContent = `${elapsed}s`;
                }
            }, 100);

            // Auto-switch tab if configured
            if (this.autoOpen && (isWeb || toolName === "google_search")) {
                this.switchTab('intel');
                const panel = document.getElementById('panel-intel');
                if (panel && panel.classList.contains('is-collapsed')) {
                    const btnToggle = document.getElementById('btn-toggle-intel');
                    if (btnToggle) btnToggle.click();
                }
            }

            try { soundSynth?.playBlip?.(); } catch (_) {}
        }

        notifyToolSuccess(toolName, args, result) {
            this.isScanning = false;
            if (this.taskTimerId) {
                clearInterval(this.taskTimerId);
                this.taskTimerId = null;
            }

            const elapsed = this.taskStartTime ? ((Date.now() - this.taskStartTime) / 1000).toFixed(1) : "0.5";
            const query = args?.query || args?.prompt || args?.topic || "";

            // Normalize results array
            let resultsList = [];
            if (Array.isArray(result)) {
                resultsList = result;
            } else if (result && Array.isArray(result.results)) {
                resultsList = result.results;
            } else if (result && result.title && result.url) {
                resultsList = [{ title: result.title, link: result.url, snippet: result.summary || "" }];
            }

            const statusEl = document.getElementById('intel-scanner-status');
            const navDot = document.getElementById('intel-nav-dot');
            const liveBadge = document.getElementById('intel-live-badge');
            const footerStatus = document.getElementById('intel-footer-status');

            if (navDot) navDot.classList.remove('active');
            if (liveBadge) liveBadge.classList.remove('active');

            if (statusEl) {
                statusEl.textContent = resultsList.length > 0
                    ? `INTEL ACQUIRED: ${resultsList.length} RESULTS (${elapsed}s)`
                    : `EXECUTION COMPLETE (${elapsed}s)`;
                statusEl.classList.remove('active');
            }

            if (footerStatus) {
                footerStatus.textContent = `ONLINE · ${resultsList.length} PACKETS`;
            }

            // Record to history and display cards
            this.addResultsToFeed(toolName, query, resultsList, elapsed, result);
        }

        notifyToolError(toolName, args, errorMsg) {
            this.isScanning = false;
            if (this.taskTimerId) {
                clearInterval(this.taskTimerId);
                this.taskTimerId = null;
            }

            const statusEl = document.getElementById('intel-scanner-status');
            const navDot = document.getElementById('intel-nav-dot');
            const liveBadge = document.getElementById('intel-live-badge');

            if (navDot) navDot.classList.remove('active');
            if (liveBadge) liveBadge.classList.remove('active');

            if (statusEl) {
                statusEl.textContent = `FAILED: ${String(errorMsg).substring(0, 30)}`;
                statusEl.classList.remove('active');
            }

            const feedContainer = document.getElementById('intel-results-list');
            const emptyState = document.getElementById('intel-empty-state');
            if (emptyState) emptyState.style.display = 'none';

            if (feedContainer) {
                const errCard = document.createElement('div');
                errCard.className = 'intel-result-card intel-error-card';
                errCard.innerHTML = `
                    <div class="intel-card-header" style="color: #ff3b30;">
                        <i class="fa-solid fa-triangle-exclamation"></i>
                        <span>${esc(toolName)} ERROR</span>
                    </div>
                    <div class="intel-card-snippet" style="color: #ff8888;">${esc(errorMsg)}</div>
                `;
                feedContainer.prepend(errCard);
            }
        }

        addResultsToFeed(toolName, query, results, elapsed, rawData) {
            const feedContainer = document.getElementById('intel-results-list');
            const emptyState = document.getElementById('intel-empty-state');
            if (emptyState) emptyState.style.display = 'none';
            if (!feedContainer) return;

            const timeStr = new Date().toLocaleTimeString();

            // Header summary entry
            const groupEl = document.createElement('div');
            groupEl.className = 'intel-result-group';
            groupEl.innerHTML = `
                <div class="intel-group-header">
                    <span class="intel-group-badge"><i class="fa-solid fa-bolt"></i> ${esc(toolName)}</span>
                    <span class="intel-group-time">${esc(timeStr)} (${elapsed}s)</span>
                </div>
                ${query ? `<div class="intel-group-query">Query: "${esc(query)}"</div>` : ''}
            `;

            if (results && results.length > 0) {
                results.forEach((item, idx) => {
                    let domain = '';
                    try {
                        if (item.link) domain = new URL(item.link).hostname.replace('www.', '');
                    } catch (_) {}

                    const card = document.createElement('div');
                    card.className = 'intel-result-card';
                    card.innerHTML = `
                        <div class="intel-card-header">
                            <span class="intel-card-index">#${idx + 1}</span>
                            ${domain ? `<span class="intel-domain-badge">${esc(domain)}</span>` : ''}
                            <a href="${esc(item.link || '#')}" target="_blank" rel="noopener noreferrer" class="intel-card-link" title="Open source">
                                <i class="fa-solid fa-arrow-up-right-from-square"></i>
                            </a>
                        </div>
                        <a href="${esc(item.link || '#')}" target="_blank" rel="noopener noreferrer" class="intel-card-title">
                            ${esc(item.title || 'Untitled Source')}
                        </a>
                        <div class="intel-card-snippet">${esc(item.snippet || '(No snippet available)')}</div>
                        <div class="intel-card-actions">
                            <button type="button" class="intel-btn-ask" title="Ask Freja to summarize this link">
                                <i class="fa-solid fa-wand-magic-sparkles"></i> Be Freja sammanfatta
                            </button>
                        </div>
                    `;

                    // Button: Ask Freja to summarize this link
                    const btnAsk = card.querySelector('.intel-btn-ask');
                    if (btnAsk && item.link) {
                        btnAsk.addEventListener('click', () => {
                            const input = document.getElementById('text-query');
                            const btnSend = document.getElementById('btn-send-text');
                            if (input && btnSend) {
                                input.value = `Sammanfatta informationen på följande länk: ${item.link}`;
                                btnSend.click();
                            }
                        });
                    }

                    groupEl.appendChild(card);
                });
            } else {
                const noResultCard = document.createElement('div');
                noResultCard.className = 'intel-result-card';
                let imgMarkup = '';
                if (rawData && rawData.screenshot_b64) {
                    imgMarkup = `
                        <div style="margin: 8px 0; border-radius: 4px; overflow: hidden; border: 1px solid rgba(0, 240, 255, 0.3);">
                            <img src="data:image/jpeg;base64,${rawData.screenshot_b64}" alt="Web Agent Viewport" style="width: 100%; height: auto; display: block;" />
                        </div>
                    `;
                }
                noResultCard.innerHTML = `
                    ${imgMarkup}
                    <div class="intel-card-snippet" style="color: var(--color-text-muted); font-style: normal; line-height: 1.4;">
                        ${esc(rawData?.summary || rawData?.message || 'Action executed successfully.')}
                    </div>
                `;
                groupEl.appendChild(noResultCard);
            }

            feedContainer.prepend(groupEl);

            // Cap list items to avoid DOM overload
            while (feedContainer.children.length > 20) {
                feedContainer.removeChild(feedContainer.lastChild);
            }
        }

        async performSearch(query) {
            this.notifyToolStart("google_search", { query });
            try {
                const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                const data = await res.json();
                this.notifyToolSuccess("google_search", { query }, data);
            } catch (err) {
                this.notifyToolError("google_search", { query }, err.message);
            }
        }

        clearHistory() {
            const feedContainer = document.getElementById('intel-results-list');
            const emptyState = document.getElementById('intel-empty-state');
            const taskBox = document.getElementById('intel-active-task');
            if (feedContainer) feedContainer.innerHTML = '';
            if (emptyState) emptyState.style.display = 'block';
            if (taskBox) taskBox.style.display = 'none';
            this.blips = [];
            const statusEl = document.getElementById('intel-scanner-status');
            if (statusEl) statusEl.textContent = 'INTEL STANDBY';
            try { soundSynth?.playClick?.(); } catch (_) {}
        }
    }

    window.FrejaIntelScanner = new FrejaIntelScanner();

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => window.FrejaIntelScanner.init());
    } else {
        window.FrejaIntelScanner.init();
    }
})();
