/**
 * F.R.E.J.A. Markdown Parser & Copy Helper
 */
window.FrejaMarkdown = {
    escapeHTML(text) {
        return text
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    },

    parseMarkdown(text) {
        const codeBlocks = [];
        const inlineSpans = [];
        // Placeholders are wrapped in NUL characters, which are stripped from the input first,
        // so model/web text can never forge a placeholder or smuggle one into a link URL.
        let html = String(text || "").replace(/\u0000/g, "");
        
        // 1. Extract and escape code blocks
        html = html.replace(/```([\s\S]*?)```/g, (match, p1) => {
            const id = `\u0000CODE_BLOCK_${codeBlocks.length}\u0000`;
            const escaped = this.escapeHTML(p1.trim());
            codeBlocks.push(`<pre><code>${escaped}</code><button class="copy-code-btn" title="Kopiera kod" onclick="window.FrejaMarkdown.copyCode(this)"><i class="fa-solid fa-copy"></i></button></pre>`);
            return id;
        });
        
        // 2. Extract and escape inline code ticks
        html = html.replace(/`([^`]+)`/g, (match, p1) => {
            const id = `\u0000INLINE_CODE_${inlineSpans.length}\u0000`;
            inlineSpans.push(`<code>${this.escapeHTML(p1)}</code>`);
            return id;
        });

        // 3. Escape HTML tags in remaining body text to prevent stored/reflected XSS
        html = this.escapeHTML(html);
        
        // 4. Parse bold symbols
        html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
        
        // 5. Parse italics
        html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>');
        
        // 6. Parse links: [label](url) - supports both http(s) and same-origin relative URLs
        //    (e.g. /api/docs/...). Protocol-relative ("//host", "/\\host") URLs are not treated as
        //    relative, and a URL may never contain a code placeholder (\u0000).
        html = html.replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/(?![\/\\]))[^\s)\u0000]+)\)/g, (match, text, url) => {
            const safeUrl = url.replace(/"/g, '%22').replace(/</g, '%3C').replace(/>/g, '%3E');
            if (url.startsWith('/api/docs/')) {
                // Report links are protected: they are fetched with the auth header (added by the
                // global fetch wrapper) and opened as a blob, so no token ever goes in the URL.
                return `<a href="${safeUrl}" data-doc-url="${safeUrl}" class="hud-link freja-doc-link">${text} <i class="fa-solid fa-arrow-up-right-from-square" style="font-size: 8px;"></i></a>`;
            }
            return `<a href="${safeUrl}" target="_blank" rel="noopener noreferrer" class="hud-link">${text} <i class="fa-solid fa-arrow-up-right-from-square" style="font-size: 8px;"></i></a>`;
        });
        
        // 7. Parse list items (lines starting with * or - or •)
        html = html.replace(/^[-*•]\s+(.+)$/gm, '• $1');
        
        // 8. Replace newlines with <br>
        html = html.replace(/\n/g, '<br>');

        // 9. Restore inline code spans. split/join instead of String.replace: a replacement
        //    string would expand `$&`, `$'` and `` $` `` patterns inside the code (XSS).
        inlineSpans.forEach((span, index) => {
            html = html.split(`\u0000INLINE_CODE_${index}\u0000`).join(span);
        });
        
        // 10. Restore code blocks
        codeBlocks.forEach((block, index) => {
            html = html.split(`\u0000CODE_BLOCK_${index}\u0000`).join(block);
        });
        
        return html;
    },

    copyCode(button) {
        const pre = button.parentElement;
        const code = pre.querySelector('code');
        if (!code) return;
        
        navigator.clipboard.writeText(code.innerText).then(() => {
            if (window.soundSynth) window.soundSynth.playNotify();
            const originalHTML = button.innerHTML;
            button.innerHTML = '<i class="fa-solid fa-check" style="color: var(--color-primary);"></i>';
            if (window.uiController) {
                window.uiController.writeLog("CODE COPIED TO SYSTEM CLIPBOARD", "sys");
            }
            setTimeout(() => {
                button.innerHTML = originalHTML;
            }, 2000);
        }).catch(err => {
            console.error("Failed to copy code: ", err);
            if (window.soundSynth) window.soundSynth.playError();
        });
    }
};

// Opens protected /api/docs/ report links: fetch with the auth header, then show as a blob.
// The tab is opened synchronously inside the click so popup blockers allow it.
document.addEventListener('click', async (e) => {
    const link = e.target.closest && e.target.closest('a.freja-doc-link');
    if (!link) return;
    e.preventDefault();
    const docUrl = link.getAttribute('data-doc-url');
    if (!docUrl || !docUrl.startsWith('/api/docs/')) return;
    const win = window.open('', '_blank');
    try {
        const res = await fetch(docUrl);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const blob = new Blob([await res.text()], { type: 'text/plain;charset=utf-8' });
        const blobUrl = URL.createObjectURL(blob);
        if (win) win.location.href = blobUrl; else window.location.href = blobUrl;
        setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
    } catch (err) {
        console.error('[DOCS] Could not open report:', err);
        if (win) win.close();
        window.uiController?.writeLog?.(`REPORT COULD NOT BE OPENED: ${err.message}`, 'err');
    }
});
