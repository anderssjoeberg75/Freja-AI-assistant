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
        const imageCards = [];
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

        // 5b. Parse images: ![alt](url). No inline JS handler: the text is already HTML-escaped,
        //     and the browser decodes entities such as &#039; back inside an onclick attribute,
        //     so a URL inside onclick="..." could break out into script. A plain link is used.
        //     The finished card is stored behind a placeholder: the link pass (6) must never run
        //     over generated attributes, or a `[label](url)` starting inside the alt text injects
        //     a quote that closes alt="" and turns the link URL into <img> attributes (onerror=).
        html = html.replace(/!\[([^\]]*)\]\(((?:https?:\/\/|\/(?![\/\\]))[^\s)\u0000]+)\)/g, (match, alt, url) => {
            // Only same-origin media (e.g. /media/selfies/...) is shown inline. A remote image is
            // fetched the moment the message renders - and again on every history reload - so a
            // prompt-injected reply could leak chat data in its URL with no click (#142). Remote
            // images become a plain link instead (handled by the link pass below).
            // Same-origin URLs are only shown inline for generated media files: an <img> pointing
            // at /api/... would be an authenticated GET (localhost bypass) that a prompt-injected
            // reply could aim at any route, e.g. one that makes the backend fetch an attacker URL
            // carrying chat data. Everything else goes through the link pass and its doc guard.
            const isInlineMedia = /^\/media\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:png|jpe?g|webp|gif)$/i.test(url) && !url.includes('..');
            if (/^https?:\/\//i.test(url) || !isInlineMedia) {
                const linkText = (alt || 'Image').replace(/<[^>]*>/g, '').replace(/\u0000[A-Z_0-9]+\u0000/g, '').replace(/[\[\]"]/g, '') || 'Image';
                return `[${linkText}](${url})`;
            }
            const safeUrl = url.replace(/"/g, '%22').replace(/</g, '%3C').replace(/>/g, '%3E');
            // Alt text is attribute content: no generated tags, code placeholders, quotes or brackets.
            const safeAlt = (alt || 'Image').replace(/<[^>]*>/g, '').replace(/\u0000[A-Z_0-9]+\u0000/g, '').replace(/[\[\]"]/g, '') || 'Image';
            const id = `\u0000IMAGE_CARD_${imageCards.length}\u0000`;
            imageCards.push(`<div class="chat-image-card" style="margin: 10px 0; text-align: center;"><a href="${safeUrl}" target="_blank" rel="noopener noreferrer"><img src="${safeUrl}" alt="${safeAlt}" class="chat-selfie-img" style="max-width: 100%; max-height: 400px; border-radius: 10px; border: 1px solid var(--color-primary-dim, #00f0ff44); box-shadow: 0 4px 20px rgba(0,0,0,0.5); cursor: pointer; transition: transform 0.2s;" /></a></div>`);
            return id;
        });

        // 6. Parse links: [label](url) - supports both http(s) and same-origin relative URLs
        //    (e.g. /api/docs/...). Protocol-relative ("//host", "/\\host") URLs are not treated as
        //    relative, and a URL may never contain a code placeholder (\u0000).
        html = html.replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/(?![\/\\]))[^\s)\u0000]+)\)/g, (match, text, url) => {
            const safeUrl = url.replace(/"/g, '%22').replace(/</g, '%3C').replace(/>/g, '%3E');
            if (url.startsWith('/')) {
                if (!this.isSafeDocUrl(url)) return text;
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

        // 9a. Restore image cards (their alt text has code placeholders stripped, see 5b).
        imageCards.forEach((card, index) => {
            html = html.split(`\u0000IMAGE_CARD_${index}\u0000`).join(card);
        });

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

    /**
     * True only for a same-origin report link of the exact form /api/docs/<file>. The raw
     * string is checked BEFORE fetch() would normalise dot segments, so `..`, encoded dots or
     * slashes, and backslashes can't walk the token-carrying fetch to another API route (#27).
     */
    isSafeDocUrl(url) {
        if (typeof url !== 'string' || !url.startsWith('/api/docs/')) return false;
        if (/\.\.|%2e|%2f|%5c|\\|[?#]/i.test(url)) return false;
        try {
            const resolved = new URL(url, window.location.origin);
            return resolved.origin === window.location.origin && /^\/api\/docs\/[^/]+$/.test(resolved.pathname);
        } catch (e) {
            return false;
        }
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
    if (!window.FrejaMarkdown?.isSafeDocUrl?.(docUrl)) {
        console.warn('[DOCS] Refused to open an unsafe report link:', docUrl);
        return;
    }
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
