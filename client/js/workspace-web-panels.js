/**
 * HUD Controller for F.R.E.J.A. Workspace, Web Agent & Barge-In controls:
 *   - Visual Playwright Browser Agent (#modal-web-agent, #btn-web-agent)
 *   - Full-Duplex Barge-In Voice Interrupt toggle (#chk-barge-in) + Escape key stop
 *   - Project Workspaces Manager (#modal-projects, #btn-projects)
 */
(function () {
    'use strict';

    // Everything interpolated into innerHTML below comes from the server or from web pages the
    // agent visited (project names, file paths, page text in the action log), so it is escaped.
    const esc = (value) => String(value ?? '')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

    const log = (msg, type = 'sys') => {
        console.log(`[HUD-PANELS] ${msg}`);
        try { window.uiController?.writeLog?.(msg, type); } catch (e) {}
    };

    // =========================================================================
    // 1. PROJECT WORKSPACES (#modal-projects)
    // =========================================================================

    const refreshProjectsUi = async () => {
        try {
            const res = await fetch('/api/projects');
            if (!res.ok) return;
            const data = await res.json();

            const badge = document.getElementById('active-project-badge');
            if (badge) badge.textContent = data.active_project || 'default';

            const activeLabel = document.getElementById('project-active-name');
            if (activeLabel) activeLabel.textContent = data.active_project || 'default';

            const listEl = document.getElementById('projects-list');
            if (listEl) {
                listEl.innerHTML = '';
                (data.projects || []).forEach((proj) => {
                    const row = document.createElement('div');
                    row.style.cssText =
                        'display:flex;align-items:center;justify-content:space-between;padding:8px 10px;' +
                        'border:1px solid var(--color-border);border-radius:6px;margin-bottom:6px;' +
                        (proj.is_active ? 'background:rgba(0,240,255,0.12);border-color:var(--color-primary);' : 'background:rgba(0,0,0,0.25);');

                    const info = document.createElement('div');
                    info.innerHTML = `
                        <strong style="font-family:var(--font-display);font-size:12px;color:var(--color-primary);">${esc(proj.name)}</strong>
                        ${proj.is_active ? '<span style="font-size:9px;margin-left:6px;padding:2px 6px;border-radius:4px;background:var(--color-primary);color:#000;font-weight:700;">ACTIVE</span>' : ''}
                        <div style="font-size:10px;color:var(--color-text-muted);">${esc(proj.description || '')} · ${Number(proj.file_count) || 0} files</div>
                    `;

                    const actions = document.createElement('div');
                    actions.style.cssText = 'display:flex;gap:6px;';
                    if (!proj.is_active) {
                        const btnSwitch = document.createElement('button');
                        btnSwitch.className = 'hud-btn btn-primary';
                        btnSwitch.style.cssText = 'padding:4px 10px;font-size:10px;';
                        btnSwitch.textContent = 'Switch';
                        btnSwitch.addEventListener('click', async () => {
                            await fetch('/api/projects/switch', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ name: proj.name }),
                            });
                            log(`WORKSPACE SWITCHED TO: ${proj.name}`);
                            refreshProjectsUi();
                        });
                        actions.appendChild(btnSwitch);
                    }
                    if (proj.name !== 'default') {
                        const btnDel = document.createElement('button');
                        btnDel.className = 'hud-btn btn-secondary';
                        btnDel.style.cssText = 'padding:4px 8px;font-size:10px;color:#ff3b30;border-color:#ff3b30;';
                        btnDel.innerHTML = '<i class="fa-solid fa-trash-can"></i>';
                        btnDel.addEventListener('click', async () => {
                            await fetch(`/api/projects/${encodeURIComponent(proj.name)}`, { method: 'DELETE' });
                            log(`WORKSPACE DELETED: ${proj.name}`, 'warn');
                            refreshProjectsUi();
                        });
                        actions.appendChild(btnDel);
                    }

                    row.appendChild(info);
                    row.appendChild(actions);
                    listEl.appendChild(row);
                });
            }

            const filesEl = document.getElementById('project-files-list');
            if (filesEl) {
                const files = data.files || [];
                if (files.length === 0) {
                    filesEl.innerHTML = '<div style="color:var(--color-text-muted);font-size:11px;text-align:center;padding:12px;">No files in this workspace yet.</div>';
                } else {
                    filesEl.innerHTML = files.map((f) =>
                        `<div style="display:flex;justify-content:space-between;padding:4px 8px;border-bottom:1px solid rgba(255,255,255,0.06);font-family:var(--font-mono);font-size:11px;">
                            <span><i class="fa-regular fa-file-lines" style="color:var(--color-primary);margin-right:6px;"></i>${esc(f.path)}</span>
                            <span style="color:var(--color-text-muted);">${Number(f.size) || 0} B</span>
                        </div>`
                    ).join('');
                }
            }
        } catch (err) {
            console.warn('[HUD-PANELS] Failed to load projects:', err);
        }
    };

    const initProjectsModal = () => {
        const modal = document.getElementById('modal-projects');
        const btnOpen = document.getElementById('btn-projects');
        const btnClose = document.getElementById('btn-close-projects');
        if (!modal) return;

        if (btnOpen) {
            btnOpen.addEventListener('click', () => {
                modal.classList.add('active');
                refreshProjectsUi();
            });
        }
        if (btnClose) {
            btnClose.addEventListener('click', () => modal.classList.remove('active'));
        }

        const btnCreate = document.getElementById('btn-create-project');
        if (btnCreate) {
            btnCreate.addEventListener('click', async () => {
                const nameEl = document.getElementById('input-project-name');
                const descEl = document.getElementById('input-project-desc');
                const name = (nameEl?.value || '').trim();
                if (!name) return;
                const res = await fetch('/api/projects/create', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, description: (descEl?.value || '').trim(), switch_to: true }),
                });
                if (res.ok) {
                    if (nameEl) nameEl.value = '';
                    if (descEl) descEl.value = '';
                    log(`PROJECT WORKSPACE CREATED & ACTIVATED: ${name}`);
                    refreshProjectsUi();
                }
            });
        }

        const btnSaveNote = document.getElementById('btn-save-project-note');
        if (btnSaveNote) {
            btnSaveNote.addEventListener('click', async () => {
                const fnameEl = document.getElementById('input-project-note-name');
                const contentEl = document.getElementById('input-project-note-content');
                const filename = (fnameEl?.value || '').trim() || `note-${Date.now()}.md`;
                const content = contentEl?.value || '';
                if (!content.trim()) return;
                const res = await fetch('/api/projects/files', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ filename, content, subfolder: 'notes' }),
                });
                if (res.ok) {
                    if (fnameEl) fnameEl.value = '';
                    if (contentEl) contentEl.value = '';
                    log(`SAVED PROJECT NOTE: ${filename}`);
                    refreshProjectsUi();
                }
            });
        }

        refreshProjectsUi();
    };

    // =========================================================================
    // 2. VISUAL PLAYWRIGHT WEB AGENT (#modal-web-agent)
    // =========================================================================

    const renderWebAgentState = (state) => {
        if (!state) return;
        const urlInput = document.getElementById('web-agent-url');
        if (urlInput && state.url && state.url !== 'about:blank' && document.activeElement !== urlInput) {
            urlInput.value = state.url;
        }
        const statusEl = document.getElementById('web-agent-status');
        if (statusEl) {
            statusEl.textContent = `${(state.status || 'idle').toUpperCase()} — ${state.title || state.url || 'Ready'}`;
        }
        const imgEl = document.getElementById('web-agent-viewport-img');
        const emptyEl = document.getElementById('web-agent-empty');
        if (imgEl && state.screenshot_b64) {
            imgEl.src = `data:image/jpeg;base64,${state.screenshot_b64}`;
            imgEl.style.display = 'block';
            if (emptyEl) emptyEl.style.display = 'none';
        }
        const logEl = document.getElementById('web-agent-log');
        if (logEl && Array.isArray(state.logs)) {
            logEl.innerHTML = state.logs.map((l) =>
                `<div><span style="color:var(--color-text-muted);">[${esc(l.timestamp)}]</span> <strong style="color:var(--color-primary);">${esc(l.action)}:</strong> ${esc(l.detail)}</div>`
            ).join('');
            logEl.scrollTop = logEl.scrollHeight;
        }
        if (state.summary) {
            const summaryEl = document.getElementById('web-agent-summary');
            if (summaryEl) {
                summaryEl.style.display = 'block';
                summaryEl.textContent = state.summary;
            }
        }
    };

    const sendWebAgentAction = async (payload) => {
        const statusEl = document.getElementById('web-agent-status');
        if (statusEl) statusEl.textContent = `EXECUTING ${payload.action.toUpperCase()}...`;
        try {
            const res = await fetch('/api/web-agent/action', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            renderWebAgentState(data);
            return data;
        } catch (err) {
            if (statusEl) statusEl.textContent = `ERROR: ${err.message || err}`;
            return null;
        }
    };

    const initWebAgentModal = () => {
        const modal = document.getElementById('modal-web-agent');
        const btnOpen = document.getElementById('btn-web-agent');
        const btnClose = document.getElementById('btn-close-web-agent');
        if (!modal) return;

        if (btnOpen) {
            btnOpen.addEventListener('click', async () => {
                modal.classList.add('active');
                try {
                    const res = await fetch('/api/web-agent/state');
                    if (res.ok) renderWebAgentState(await res.json());
                } catch (e) {}
            });
        }
        if (btnClose) {
            btnClose.addEventListener('click', () => modal.classList.remove('active'));
        }

        const urlInput = document.getElementById('web-agent-url');
        const btnGo = document.getElementById('btn-web-agent-go');
        const goUrl = () => {
            const u = (urlInput?.value || '').trim();
            if (u) sendWebAgentAction({ action: 'navigate', url: u });
        };
        if (btnGo) btnGo.addEventListener('click', goUrl);
        if (urlInput) {
            urlInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') goUrl();
            });
        }

        const bindSimple = (id, payload) => {
            const el = document.getElementById(id);
            if (el) el.addEventListener('click', () => sendWebAgentAction(payload));
        };
        bindSimple('btn-web-agent-back', { action: 'back' });
        bindSimple('btn-web-agent-forward', { action: 'forward' });
        bindSimple('btn-web-agent-reload', { action: 'reload' });
        bindSimple('btn-web-agent-scroll-up', { action: 'scroll', direction: 'up', amount: 450 });
        bindSimple('btn-web-agent-scroll-down', { action: 'scroll', direction: 'down', amount: 450 });

        // Interactive click directly on the browser screenshot viewport!
        const imgEl = document.getElementById('web-agent-viewport-img');
        if (imgEl) {
            imgEl.addEventListener('click', (e) => {
                const rect = imgEl.getBoundingClientRect();
                if (!rect.width || !rect.height) return;
                const x = Math.round(((e.clientX - rect.left) / rect.width) * 1280);
                const y = Math.round(((e.clientY - rect.top) / rect.height) * 800);
                sendWebAgentAction({ action: 'click', x, y });
            });
        }

        const typeInput = document.getElementById('web-agent-type-input');
        const btnType = document.getElementById('btn-web-agent-type');
        const sendType = () => {
            const text = typeInput?.value || '';
            if (!text) return;
            sendWebAgentAction({ action: 'type', text, press_enter: true });
            if (typeInput) typeInput.value = '';
        };
        if (btnType) btnType.addEventListener('click', sendType);
        if (typeInput) {
            typeInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') sendType();
            });
        }

        const taskInput = document.getElementById('web-agent-task-input');
        const btnTask = document.getElementById('btn-web-agent-task');
        const runTask = () => {
            const prompt = (taskInput?.value || '').trim();
            if (!prompt) return;
            sendWebAgentAction({
                action: 'task',
                prompt,
                url: (urlInput?.value || '').trim() || null,
                max_steps: 4,
            });
        };
        if (btnTask) btnTask.addEventListener('click', runTask);
        if (taskInput) {
            taskInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') runTask();
            });
        }
    };

    // =========================================================================
    // 3. BARGE-IN VOICE INTERRUPT TOGGLE & ESCAPE KEY
    // =========================================================================

    const initBargeInControls = () => {
        const chkBargeIn = document.getElementById('chk-barge-in');
        if (chkBargeIn) {
            const saved = localStorage.getItem('freja_barge_in') !== 'false';
            chkBargeIn.checked = saved;
            chkBargeIn.addEventListener('change', () => {
                const enabled = chkBargeIn.checked;
                localStorage.setItem('freja_barge_in', String(enabled));
                if (window.uiController && window.uiController.speech) {
                    window.uiController.speech.bargeInEnabled = enabled;
                }
                log(`VOICE BARGE-IN INTERRUPT: ${enabled ? 'ON' : 'OFF'}`);
            });
        }

        // Pressing Escape immediately silences Freja if she is speaking
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && window.uiController?.speech?.isSpeaking) {
                window.uiController.speech.stopSpeaking('escape-key');
                log('SPEECH OUTPUT INTERRUPTED (ESC)');
            }
        });
    };

    const init = () => {
        initProjectsModal();
        initWebAgentModal();
        initBargeInControls();
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    window.FrejaWorkspacePanels = {
        refreshProjectsUi,
        sendWebAgentAction,
    };
})();

