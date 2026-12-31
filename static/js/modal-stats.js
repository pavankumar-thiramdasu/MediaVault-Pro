// ============================================================================
// MediaVault Pro v7.1 — Vault Statistics, Activity Heatmap & Yearly Wrapped
// (static/js/modal-stats.js)
// ============================================================================

let statsModalEventsBound = false;
let activeStatsTab = 'overview';
let selectedWrappedYear = new Date().getFullYear();

function isCurrentlyOffline() {
    return typeof isOfflineMode !== 'undefined' && !!isOfflineMode;
}

function ensureStatsModalTabsLayout() {
    const modal = document.getElementById('stats-modal');
    if (!modal || document.getElementById('stats-tab-bar')) return;

    const card = modal.querySelector('.mv-modal-card');
    if (!card || card.children.length < 2) return;

    const headerEl = card.children[0];
    const overviewBody = card.children[1];
    overviewBody.id = 'stats-overview-panel';

    const tabBar = document.createElement('div');
    tabBar.id = 'stats-tab-bar';
    tabBar.setAttribute('role', 'tablist');
    tabBar.className = 'flex items-center justify-between gap-2 px-5 bg-slate-950 border-b border-slate-800 shrink-0';
    tabBar.innerHTML = `
        <div class="flex items-center gap-1">
            <button type="button" role="tab" id="stats-tab-btn-overview" data-stats-tab="overview"
                    class="px-3.5 py-2.5 text-xs font-semibold text-indigo-400 border-b-2 border-indigo-500">
                📊 Overview &amp; Heatmap
            </button>
            <button type="button" role="tab" id="stats-tab-btn-wrapped" data-stats-tab="wrapped"
                    class="px-3.5 py-2.5 text-xs font-semibold text-slate-400 hover:text-white">
                ✨ Yearly Wrapped
            </button>
        </div>
        <div id="stats-wrapped-year-wrap" class="hidden flex items-center gap-2 py-1.5">
            <label for="wrapped-year-select" class="text-[11px] font-semibold text-slate-400">Year:</label>
            <select id="wrapped-year-select" aria-label="Select Wrapped year"
                    class="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1 text-xs text-amber-300 font-bold focus:outline-none focus:border-indigo-500">
                <option value="${selectedWrappedYear}">${selectedWrappedYear}</option>
            </select>
        </div>
    `;

    const wrappedPanel = document.createElement('div');
    wrappedPanel.id = 'stats-wrapped-panel';
    wrappedPanel.className = 'hidden p-6 overflow-y-auto flex-1 space-y-5';

    headerEl.insertAdjacentElement('afterend', tabBar);
    overviewBody.insertAdjacentElement('afterend', wrappedPanel);
}

function switchStatsModalTab(tab = 'overview') {
    ensureStatsModalTabsLayout();
    activeStatsTab = tab === 'wrapped' ? 'wrapped' : 'overview';

    const ovPanel = document.getElementById('stats-overview-panel');
    const wrPanel = document.getElementById('stats-wrapped-panel');
    const ovBtn = document.getElementById('stats-tab-btn-overview');
    const wrBtn = document.getElementById('stats-tab-btn-wrapped');
    const yearWrap = document.getElementById('stats-wrapped-year-wrap');

    const isWrapped = activeStatsTab === 'wrapped';
    if (ovPanel) ovPanel.classList.toggle('hidden', isWrapped);
    if (wrPanel) wrPanel.classList.toggle('hidden', !isWrapped);
    if (yearWrap) yearWrap.classList.toggle('hidden', !isWrapped);

    if (ovBtn) {
        ovBtn.setAttribute('aria-selected', isWrapped ? 'false' : 'true');
        ovBtn.className = !isWrapped
            ? 'px-3.5 py-2.5 text-xs font-semibold text-indigo-400 border-b-2 border-indigo-500'
            : 'px-3.5 py-2.5 text-xs font-semibold text-slate-400 hover:text-white';
    }
    if (wrBtn) {
        wrBtn.setAttribute('aria-selected', isWrapped ? 'true' : 'false');
        wrBtn.className = isWrapped
            ? 'px-3.5 py-2.5 text-xs font-semibold text-amber-400 border-b-2 border-amber-400'
            : 'px-3.5 py-2.5 text-xs font-semibold text-slate-400 hover:text-white';
    }

    if (isWrapped) {
        loadYearlyWrappedInStatsModal(selectedWrappedYear);
    }
}

function openStatsModal(initialTab = 'overview') {
    ensureStatsModalTabsLayout();
    const activeItems = mediaItems.filter(i => !i.is_trashed);
    document.getElementById('stat-total-anime').innerText = activeItems.filter(i => i.type === 'anime').length;
    document.getElementById('stat-total-manga').innerText = activeItems.filter(i => i.type === 'manga').length;
    if (document.getElementById('stat-total-novel')) {
        document.getElementById('stat-total-novel').innerText = activeItems.filter(i => i.type === 'novel').length;
    }
    document.getElementById('stat-total-movies').innerText = activeItems.filter(i => i.type === 'movie').length;
    document.getElementById('stat-total-tv').innerText = activeItems.filter(i => i.type === 'tv').length;

    let totalEps = 0, totalChaps = 0, totalMinutes = 0, totalRewatches = 0;
    const scoreDist = { 10: 0, 9: 0, 8: 0, 7: 0, 6: 0, 5: 0, 4: 0, 3: 0, 2: 0, 1: 0 };
    let scoredSum = 0, scoredCnt = 0;

    activeItems.forEach(i => {
        const p = int(i.progress || 0);
        const rw = int(i.rewatch_count || 0);
        totalRewatches += rw;
        const multiplier = 1 + rw;

        if (i.type === 'manga' || i.type === 'novel') {
            totalChaps += p * multiplier;
            totalMinutes += (p * multiplier) * 4;
        } else if (i.type === 'movie') {
            totalEps += p * multiplier;
            totalMinutes += (p * multiplier) * 115;
        } else {
            totalEps += p * multiplier;
            totalMinutes += (p * multiplier) * 24;
        }

        const sc = int(i.score || 0);
        if (sc >= 1 && sc <= 10) {
            scoreDist[sc] = (scoreDist[sc] || 0) + 1;
            scoredSum += sc;
            scoredCnt += 1;
        }
    });

    const totalHours = Math.round(totalMinutes / 60);
    const avgScore = scoredCnt > 0 ? (scoredSum / scoredCnt).toFixed(2) : '—';

    const deepMetricsEl = document.getElementById('stat-deep-consumption-metrics');
    if (deepMetricsEl) {
        deepMetricsEl.innerHTML = `
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Total Episodes Watched</p>
                <p class="text-lg font-bold text-indigo-400 mt-0.5">${totalEps.toLocaleString()}</p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Chapters / Vols Read</p>
                <p class="text-lg font-bold text-purple-400 mt-0.5">${totalChaps.toLocaleString()}</p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Est. Watch/Read Time</p>
                <p class="text-lg font-bold text-emerald-400 mt-0.5">${totalHours.toLocaleString()} hrs <span class="text-[10px] text-slate-400 font-normal">(${(totalHours / 24).toFixed(1)}d)</span></p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Avg Score • Rewatches</p>
                <p class="text-lg font-bold text-amber-400 mt-0.5">★ ${avgScore} <span class="text-[10px] text-slate-400 font-normal">• 🔄 ${totalRewatches}</span></p>
            </div>
        `;
    }

    const scoreChartEl = document.getElementById('stat-score-distribution');
    if (scoreChartEl) {
        const maxScoreBucket = Math.max(1, ...Object.values(scoreDist));
        scoreChartEl.innerHTML = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map(star => {
            const cnt = scoreDist[star] || 0;
            const widthPct = Math.round((cnt / maxScoreBucket) * 100);
            return `
                <div class="flex items-center gap-2 text-xs">
                    <span class="w-10 text-right font-bold text-amber-400">★ ${star}</span>
                    <div class="flex-1 h-3 bg-slate-900 rounded-full overflow-hidden border border-slate-800">
                        <div class="h-full bg-gradient-to-r from-indigo-500 to-amber-400 transition-all" style="width: ${widthPct}%"></div>
                    </div>
                    <span class="w-8 text-[11px] text-slate-400 font-mono">${cnt}</span>
                </div>
            `;
        }).join('');
    }

    const stCounts = {};
    activeItems.forEach(i => { stCounts[i.status] = (stCounts[i.status] || 0) + 1; });
    document.getElementById('stat-status-breakdown').innerHTML = Object.entries(stCounts).map(([st, cnt]) => `
        <div class="bg-slate-900 p-3 rounded-lg border border-slate-800">
            <p class="text-[11px] text-slate-400">${escapeHtml(st)}</p>
            <p class="text-lg font-bold text-white mt-0.5">${cnt}</p>
        </div>
    `).join('') || '<p class="text-xs text-slate-500">No data</p>';

    const genreCounts = {};
    activeItems.forEach(i => (i.genres || []).forEach(g => { genreCounts[g] = (genreCounts[g] || 0) + 1; }));
    document.getElementById('stat-genres-breakdown').innerHTML = Object.entries(genreCounts)
        .sort((a, b) => b[1] - a[1])
        .map(([g, c]) => `<span class="px-2.5 py-1 text-xs bg-slate-900 text-slate-300 border border-slate-800 rounded-lg">${escapeHtml(g)} (${c})</span>`)
        .join('') || '<p class="text-xs text-slate-500">No genres</p>';

    document.getElementById('stats-modal').classList.remove('hidden');
    switchStatsModalTab(initialTab);
    if (typeof lucide !== 'undefined') lucide.createIcons();
    loadActivityHeatmapInStatsModal();
}

function openYearlyWrappedModal() {
    openStatsModal('wrapped');
}

function closeStatsModal() {
    closeModalById('stats-modal');
}

async function loadActivityHeatmapInStatsModal() {
    const gridEl = document.getElementById('stat-activity-heatmap');
    const summaryEl = document.getElementById('stat-heatmap-summary');
    const trendEl = document.getElementById('stat-weekly-trend');
    if (!gridEl) return;

    if (!usePythonSQLite || isCurrentlyOffline()) {
        gridEl.innerHTML = `<span class="text-xs text-slate-500 italic">Connect to SQLite server to load your yearly activity heatmap.</span>`;
        return;
    }

    gridEl.innerHTML = `<span class="text-xs text-emerald-400 animate-pulse">Loading heatmap...</span>`;
    try {
        const res = await apiFetch('/api/stats/activity?days=182', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();

        const dayMap = new Map();
        (data.daily || []).forEach((d) => dayMap.set(d.date, d));

        if (summaryEl) {
            summaryEl.innerHTML = `
                <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30 font-bold">🔥 Streak: ${int(data.current_streak)}d</span>
                <span class="px-2 py-0.5 rounded bg-slate-900 text-slate-300 border border-slate-800 font-semibold">Best: ${int(data.longest_streak)}d</span>
                <span class="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-semibold">${int(data.total_units).toLocaleString()} units (${int(data.active_days)} active days)</span>
            `;
        }

        const today = new Date();
        today.setHours(0, 0, 0, 0);
        const start = new Date(today);
        start.setDate(today.getDate() - 181);
        start.setDate(start.getDate() - start.getDay());

        const cells = [];
        const cur = new Date(start);
        while (cur <= today) {
            const ymd = cur.toISOString().slice(0, 10);
            const rec = dayMap.get(ymd);
            const tot = rec ? int(rec.total) : 0;
            const lvl = tot === 0 ? 0 : (tot <= 2 ? 1 : (tot <= 6 ? 2 : (tot <= 14 ? 3 : 4)));
            const tip = rec
                ? `${ymd}: ${tot} total (${rec.chapters || 0} ch, ${rec.episodes || 0} ep)`
                : `${ymd}: No logged progress`;
            cells.push(`<div class="mv-heatmap-cell mv-hm-${lvl}" title="${escapeHtml(tip)}"></div>`);
            cur.setDate(cur.getDate() + 1);
        }
        gridEl.innerHTML = cells.join('');

        if (trendEl && Array.isArray(data.weekly_trend)) {
            const maxW = Math.max(1, ...data.weekly_trend.map((w) => int(w.total)));
            trendEl.innerHTML = `
                <div class="flex items-center justify-between mb-1.5">
                    <span class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Weekly Chapters &amp; Episodes Trend (Last 12 Weeks)</span>
                    <span class="text-[10px] text-slate-500">${int(data.chapters_total)} ch • ${int(data.episodes_total)} ep</span>
                </div>
                <div class="mv-weekly-trend-grid">
                    ${data.weekly_trend.map((w) => {
                        const hPct = w.total > 0 ? Math.max(10, Math.round((w.total / maxW) * 100)) : 4;
                        return `
                            <div class="flex flex-col items-center gap-1 h-full justify-end" title="${escapeHtml(w.label)}: ${w.total} (${w.chapters} ch, ${w.episodes} ep)">
                                <div class="w-full rounded-t bg-gradient-to-t from-indigo-600 to-emerald-400 transition-all" style="height:${hPct}%; opacity:${w.total > 0 ? 1 : 0.2}"></div>
                                <span class="text-[8px] text-slate-500 truncate w-full text-center">${escapeHtml(w.label.split(' ')[1] || w.label)}</span>
                            </div>
                        `;
                    }).join('')}
                </div>
            `;
        }
    } catch (_) {
        gridEl.innerHTML = `<span class="text-xs text-slate-500 italic">Could not load activity heatmap.</span>`;
    }
}

async function loadYearlyWrappedInStatsModal(year = null) {
    const panel = document.getElementById('stats-wrapped-panel');
    const yearSel = document.getElementById('wrapped-year-select');
    if (!panel) return;

    const targetYr = year || selectedWrappedYear || new Date().getFullYear();
    selectedWrappedYear = targetYr;

    if (!usePythonSQLite || isCurrentlyOffline()) {
        panel.innerHTML = `<p class="text-xs text-slate-500 italic text-center py-8">Connect to your MediaVault SQLite server to generate your Yearly Wrapped recap.</p>`;
        return;
    }

    panel.innerHTML = `<p class="text-xs text-amber-300 animate-pulse text-center py-8">Building your ${escapeHtml(String(targetYr))} MediaVault Wrapped...</p>`;

    try {
        const res = await apiFetch(`/api/stats/wrapped?year=${encodeURIComponent(targetYr)}`, { cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const w = await res.json();

        if (yearSel && Array.isArray(w.available_years) && w.available_years.length > 0) {
            yearSel.innerHTML = w.available_years.map((yr) =>
                `<option value="${yr}" ${yr === w.year ? 'selected' : ''}>${yr}</option>`
            ).join('');
        }

        const monthly = Array.isArray(w.monthly) ? w.monthly : [];
        const maxMonth = Math.max(1, ...monthly.map((m) => int(m.total)));
        const topGenres = Array.isArray(w.top_genres) ? w.top_genres : [];
        const topRated = Array.isArray(w.top_rated) ? w.top_rated : [];
        const fallbackCover = 'https://placehold.co/80x120/1e293b/94a3b8?text=MV';

        panel.innerHTML = `
            <!-- Hero Recap Banner -->
            <div class="mv-wrapped-hero">
                <div class="flex flex-wrap items-center justify-between gap-3">
                    <div>
                        <span class="px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/40 text-[10px] font-bold uppercase tracking-wider">✨ MediaVault Wrapped</span>
                        <h4 class="text-xl sm:text-2xl font-bold text-white mt-2">Your ${escapeHtml(String(w.year))} in Review</h4>
                        <p class="text-xs text-slate-300 mt-0.5">
                            ${int(w.total_units).toLocaleString()} chapters &amp; episodes logged across ${int(w.active_days)} active day${int(w.active_days) === 1 ? '' : 's'} (~${Number(w.est_hours || 0).toLocaleString()} hrs)
                        </p>
                    </div>
                    <div class="text-right">
                        <p class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Longest Streak</p>
                        <p class="text-2xl font-bold text-amber-400">🔥 ${int(w.longest_streak)}d</p>
                    </div>
                </div>

                <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 mt-4">
                    <div class="bg-slate-950/75 p-3 rounded-xl border border-slate-800/90">
                        <p class="text-[10px] text-slate-400 uppercase font-semibold">Chapters Read</p>
                        <p class="text-lg font-bold text-purple-300 mt-0.5">${int(w.chapters_total).toLocaleString()}</p>
                    </div>
                    <div class="bg-slate-950/75 p-3 rounded-xl border border-slate-800/90">
                        <p class="text-[10px] text-slate-400 uppercase font-semibold">Episodes Watched</p>
                        <p class="text-lg font-bold text-indigo-300 mt-0.5">${int(w.episodes_total).toLocaleString()}</p>
                    </div>
                    <div class="bg-slate-950/75 p-3 rounded-xl border border-slate-800/90">
                        <p class="text-[10px] text-slate-400 uppercase font-semibold">Completed in ${escapeHtml(String(w.year))}</p>
                        <p class="text-lg font-bold text-emerald-400 mt-0.5">${int(w.completed_count)} titles</p>
                    </div>
                    <div class="bg-slate-950/75 p-3 rounded-xl border border-slate-800/90">
                        <p class="text-[10px] text-slate-400 uppercase font-semibold">Year Avg Score</p>
                        <p class="text-lg font-bold text-amber-400 mt-0.5">${w.average_score ? `★ ${w.average_score}` : '—'}</p>
                    </div>
                </div>
            </div>

            <!-- Peak Highlights -->
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                    <p class="text-[10px] font-bold uppercase text-cyan-400">Peak Month</p>
                    <p class="text-base font-bold text-white mt-1">${w.busiest_month ? `${escapeHtml(w.busiest_month.month)} ${w.year}` : '—'}</p>
                    <p class="text-[11px] text-slate-400">${w.busiest_month ? `${int(w.busiest_month.total).toLocaleString()} units logged` : 'No logged activity yet'}</p>
                </div>
                <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                    <p class="text-[10px] font-bold uppercase text-emerald-400">Favorite Day of Week</p>
                    <p class="text-base font-bold text-white mt-1">${w.busiest_weekday ? escapeHtml(w.busiest_weekday.day) : '—'}</p>
                    <p class="text-[11px] text-slate-400">${w.busiest_weekday ? `${int(w.busiest_weekday.total).toLocaleString()} total units` : 'Log +1 progress to unlock'}</p>
                </div>
                <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                    <p class="text-[10px] font-bold uppercase text-amber-400">Biggest Single Day</p>
                    <p class="text-base font-bold text-white mt-1">${w.best_day ? escapeHtml(w.best_day.date) : '—'}</p>
                    <p class="text-[11px] text-slate-400">${w.best_day ? `${int(w.best_day.total).toLocaleString()} units in one day` : 'No binge day recorded yet'}</p>
                </div>
            </div>

            <!-- 12-Month Consumption Chart -->
            <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-2.5">
                <div class="flex items-center justify-between gap-2">
                    <p class="text-xs font-bold uppercase tracking-wider text-slate-300">Month-by-Month Pace (${escapeHtml(String(w.year))})</p>
                    <span class="text-[10px] text-slate-500">Chapters + Episodes logged</span>
                </div>
                <div class="mv-wrapped-monthly-grid">
                    ${monthly.map((m) => {
                        const hPct = m.total > 0 ? Math.max(10, Math.round((m.total / maxMonth) * 100)) : 4;
                        return `
                            <div class="flex flex-col items-center gap-1 h-full justify-end" title="${escapeHtml(m.month)} ${w.year}: ${m.total} (${m.chapters} ch, ${m.episodes} ep)">
                                <span class="text-[9px] text-slate-400 font-mono">${m.total > 0 ? m.total : ''}</span>
                                <div class="w-full rounded-t bg-gradient-to-t from-indigo-600 via-purple-500 to-amber-400 transition-all" style="height:${hPct}%; opacity:${m.total > 0 ? 1 : 0.18}"></div>
                                <span class="text-[10px] text-slate-400 font-semibold">${escapeHtml(m.month)}</span>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>

            <!-- Top Genres & Top Rated (8+) Titles -->
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-2.5">
                    <p class="text-xs font-bold uppercase tracking-wider text-indigo-300">Top Genres ${w.genre_scope === 'year' ? `(${w.year})` : '(All-Time)'}</p>
                    <div class="flex flex-wrap gap-1.5">
                        ${topGenres.length > 0
                            ? topGenres.map((g, idx) => `
                                <span class="px-2.5 py-1 rounded-lg text-xs font-semibold border ${idx === 0 ? 'bg-indigo-600/25 text-indigo-200 border-indigo-500/45' : 'bg-slate-900 text-slate-300 border-slate-800'}">
                                    ${escapeHtml(g.genre)} <span class="text-[10px] opacity-70">(${g.count})</span>
                                </span>
                            `).join('')
                            : '<span class="text-xs text-slate-500 italic">No genre data yet.</span>'}
                    </div>
                </div>

                <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-2.5">
                    <p class="text-xs font-bold uppercase tracking-wider text-amber-300">Standout 8+ Rated Titles</p>
                    <div class="space-y-1.5">
                        ${topRated.length > 0
                            ? topRated.map((t) => {
                                const safeThumb = escapeHtml(sanitizeExternalUrl(t.thumbnail, fallbackCover));
                                return `
                                    <button type="button" data-stats-open-item="${escapeHtml(t.id)}"
                                            class="w-full text-left bg-slate-900 hover:bg-slate-800 border border-slate-800 hover:border-indigo-500 rounded-lg p-2 flex items-center justify-between gap-2.5 transition-all">
                                        <div class="flex items-center gap-2.5 min-w-0 flex-1">
                                            <img src="${safeThumb}" data-wrapped-thumb="1" alt="" class="w-8 h-11 object-cover rounded shrink-0">
                                            <div class="min-w-0 flex-1">
                                                <p class="text-xs font-bold text-slate-100 truncate">${escapeHtml(t.title)}</p>
                                                <p class="text-[10px] text-slate-400 uppercase">${escapeHtml(t.type)} • ${escapeHtml(t.status)}</p>
                                            </div>
                                        </div>
                                        <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/35 text-xs font-bold shrink-0">★ ${int(t.score)}</span>
                                    </button>
                                `;
                            }).join('')
                            : '<p class="text-xs text-slate-500 italic">Rate your favorites 8+ to see them featured here.</p>'}
                    </div>
                </div>
            </div>
        `;

        panel.querySelectorAll('img[data-wrapped-thumb]').forEach((img) => {
            img.addEventListener('error', () => { img.src = fallbackCover; }, { once: true });
        });
    } catch (_) {
        panel.innerHTML = `<p class="text-xs text-red-400 text-center py-8">Could not load Yearly Wrapped data.</p>`;
    }
}

function bindStatsModalEvents() {
    if (statsModalEventsBound) return;
    statsModalEventsBound = true;

    document.addEventListener('click', (e) => {
        const tabBtn = e.target.closest('[data-stats-tab]');
        if (tabBtn) {
            const tab = tabBtn.getAttribute('data-stats-tab');
            if (tab) switchStatsModalTab(tab);
            return;
        }

        const openItemBtn = e.target.closest('[data-stats-open-item]');
        if (openItemBtn) {
            const itemId = openItemBtn.getAttribute('data-stats-open-item');
            closeStatsModal();
            if (itemId && typeof openDetailModal === 'function') openDetailModal(itemId);
        }
    });

    document.addEventListener('change', (e) => {
        if (e.target && e.target.id === 'wrapped-year-select') {
            const yr = parseInt(e.target.value, 10);
            if (!Number.isNaN(yr)) loadYearlyWrappedInStatsModal(yr);
        }
    });
}

bindStatsModalEvents();