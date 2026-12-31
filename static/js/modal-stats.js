// ============================================================================
// MediaVault Pro v7.1 — Vault Statistics Modal, Activity Heatmap & Streaks
// (static/js/modal-stats.js)
// ============================================================================

function isCurrentlyOffline() {
    return typeof isOfflineMode !== 'undefined' && !!isOfflineMode;
}

function openStatsModal() {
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
    if (typeof lucide !== 'undefined') lucide.createIcons();
    loadActivityHeatmapInStatsModal();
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
                    <span class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Weekly Chapters & Episodes Trend (Last 12 Weeks)</span>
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