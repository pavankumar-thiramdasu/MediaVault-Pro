// ============================================================================
// MediaVault Pro v7.1.1 — External Sharing (WhatsApp, Email, Copy & Web Share)
// (static/js/external-share.js)
// ============================================================================

(function () {
    let sharePopover = null;
    let activeShareItemId = null;

    function ensurePopover() {
        if (sharePopover) return sharePopover;
        sharePopover = document.createElement('div');
        sharePopover.id = 'mv-external-share-popover';
        sharePopover.className = 'mv-share-popover hidden';
        sharePopover.setAttribute('role', 'dialog');
        sharePopover.setAttribute('aria-label', 'Share title options');
        sharePopover.addEventListener('click', (e) => e.stopPropagation());
        document.body.appendChild(sharePopover);
        return sharePopover;
    }

    function hideExternalSharePopover() {
        if (sharePopover) sharePopover.classList.add('hidden');
        activeShareItemId = null;
    }

    function buildSharePayload(item) {
        const title = String((item && item.title) || 'MediaVault Title').trim();
        const prog = parseInt(item && item.progress, 10) || 0;
        const tot = parseInt(item && item.total, 10) || 0;
        const unit = (typeof getShortUnitLabel === 'function') ? getShortUnitLabel(item) : '';
        const progressStr = tot > 0 ? `${prog}/${tot} ${unit}` : (prog > 0 ? `${prog} ${unit}` : '');

        let url = '';
        if (typeof parseItemLinks === 'function') {
            const entries = parseItemLinks(item).filter((e) => !e.isWiki);
            if (entries.length > 0 && entries[0].url) {
                url = entries[0].url;
            }
        }
        if (!url && item && item.anilistId) {
            const mediaPath = (item.type === 'manga' || item.type === 'novel') ? 'manga' : 'anime';
            url = `https://anilist.co/${mediaPath}/${item.anilistId}`;
        }
        if (!url) {
            url = window.location.origin;
        }

        const safeUrl = (typeof sanitizeExternalUrl === 'function')
            ? sanitizeExternalUrl(url, window.location.origin)
            : url;

        const statusStr = item && item.status ? ` [${item.status}]` : '';
        const summary = `${title}${statusStr}${progressStr ? ` — ${progressStr}` : ''}`;
        const fullText = `${summary}\n${safeUrl}`;
        return { title, summary, safeUrl, fullText };
    }

    function openExternalSharePopover(anchorEl, itemId) {
        if (!anchorEl || typeof mediaItems === 'undefined') return;
        const item = mediaItems.find((i) => String(i.id) === String(itemId));
        if (!item) return;

        const pop = ensurePopover();
        if (!pop.classList.contains('hidden') && activeShareItemId === String(itemId)) {
            hideExternalSharePopover();
            return;
        }
        activeShareItemId = String(itemId);

        const { title, summary, safeUrl, fullText } = buildSharePayload(item);
        const waHref = `https://wa.me/?text=${encodeURIComponent(fullText)}`;
        const mailHref = `mailto:?subject=${encodeURIComponent(`MediaVault: ${title}`)}&body=${encodeURIComponent(fullText)}`;
        const hasNativeShare = typeof navigator !== 'undefined' && typeof navigator.share === 'function';
        const isShared = !!item.is_shared;

        pop.innerHTML = `
            <div class="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-400 border-b border-slate-800 mb-1 truncate">
                Share: ${escapeHtml(title)}
            </div>
            ${hasNativeShare ? `
                <button type="button" data-ext-share="native" class="mv-share-option">
                    <span>📱 Share via Device...</span>
                    <span class="text-[10px] text-emerald-400">OS</span>
                </button>
            ` : ''}
            <a href="${escapeHtml(waHref)}" target="_blank" rel="noopener noreferrer" class="mv-share-option">
                <span>💬 WhatsApp</span>
                <span class="text-[10px] text-emerald-400">↗</span>
            </a>
            <a href="${escapeHtml(mailHref)}" class="mv-share-option">
                <span>✉️ Email</span>
                <span class="text-[10px] text-sky-400">↗</span>
            </a>
            <button type="button" data-ext-share="copy-link" class="mv-share-option">
                <span>🔗 Copy Link</span>
                <span class="text-[10px] text-indigo-300">URL</span>
            </button>
            <button type="button" data-ext-share="copy-text" class="mv-share-option">
                <span>📋 Copy Title + Progress</span>
                <span class="text-[10px] text-slate-400">TXT</span>
            </button>
            ${!(typeof isReadOnlyVault === 'function' && isReadOnlyVault()) ? `
                <div class="border-t border-slate-800 mt-1 pt-1">
                    <button type="button" data-ext-share="toggle-vault" class="mv-share-option">
                        <span>👥 ${isShared ? 'Unshare in Vault' : 'Share in Vault'}</span>
                        <span class="text-[10px] text-purple-300">${isShared ? 'ON' : 'OFF'}</span>
                    </button>
                </div>
            ` : ''}
        `;

        pop.dataset.shareTitle = title;
        pop.dataset.shareText = fullText;
        pop.dataset.shareUrl = safeUrl;
        pop.dataset.shareItemId = String(item.id);

        pop.classList.remove('hidden');

        const rect = anchorEl.getBoundingClientRect();
        const popW = pop.offsetWidth || 248;
        const popH = pop.offsetHeight || 200;
        let left = rect.left;
        if (left + popW > window.innerWidth - 8) left = window.innerWidth - popW - 8;
        if (left < 8) left = 8;

        let top = rect.bottom + 6;
        if (top + popH > window.innerHeight - 8) {
            top = Math.max(8, rect.top - popH - 6);
        }

        pop.style.left = `${Math.round(left)}px`;
        pop.style.top = `${Math.round(top)}px`;
    }

    document.addEventListener('click', async (e) => {
        const popAction = e.target.closest('[data-ext-share]');
        if (popAction && sharePopover) {
            e.preventDefault();
            e.stopPropagation();
            const mode = popAction.getAttribute('data-ext-share');
            const title = sharePopover.dataset.shareTitle || '';
            const text = sharePopover.dataset.shareText || '';
            const url = sharePopover.dataset.shareUrl || '';
            const itemId = sharePopover.dataset.shareItemId || '';

            if (mode === 'native' && navigator.share) {
                try {
                    await navigator.share({ title, text, url });
                } catch (_) {}
                hideExternalSharePopover();
                return;
            }
            if (mode === 'copy-link') {
                if (typeof copyToClipboard === 'function') copyToClipboard(url);
                hideExternalSharePopover();
                return;
            }
            if (mode === 'copy-text') {
                if (typeof copyToClipboard === 'function') copyToClipboard(text);
                hideExternalSharePopover();
                return;
            }
            if (mode === 'toggle-vault') {
                hideExternalSharePopover();
                if (itemId && typeof toggleItemShare === 'function') toggleItemShare(itemId);
                return;
            }
            return;
        }

        const cardShareBtn = e.target.closest('[data-card-action="toggle-share"]');
        if (cardShareBtn) {
            if (typeof isBulkSelectMode !== 'undefined' && isBulkSelectMode) return;
            e.preventDefault();
            e.stopPropagation();
            const itemId = cardShareBtn.getAttribute('data-item-id');
            if (itemId) openExternalSharePopover(cardShareBtn, itemId);
            return;
        }

        if (sharePopover && !sharePopover.classList.contains('hidden') && !e.target.closest('#mv-external-share-popover')) {
            hideExternalSharePopover();
        }
    });

    window.addEventListener('scroll', hideExternalSharePopover, { passive: true, capture: true });
    window.addEventListener('resize', hideExternalSharePopover, { passive: true });
    window.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') hideExternalSharePopover();
    });
})();