import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadCSS, loadJS } from "@web/core/assets";
import { user } from "@web/core/user";
import { _t } from "@web/core/l10n/translation";
import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";

const LIB = "/medsos/static/lib";
const PRIMARY = "#71639e";
const PRIMARY_LIGHT = "#a78bfa";
const MUTED = "#6b7280";
const GRID = "#f3f4f6";
const SENTIMENT_COLORS = { positive: "#10b981", neutral: "#9ca3af", negative: "#ef4444" };
const TOOLTIP = {
    backgroundColor: "#1f2937e6",
    borderColor: "#1f2937",
    textStyle: { color: "#fff", fontSize: 12 },
};
const PRESETS = [
    { key: "7", days: 7, label: _t("7 days") },
    { key: "30", days: 30, label: _t("30 days") },
    { key: "90", days: 90, label: _t("90 days") },
    { key: "365", days: 365, label: _t("1 year") },
];

/**
 * Medsos KPI dashboard: reach, engagement, best time to post and top content of the posts
 * published in a period. Data comes from medsos.dashboard.get_dashboard_data; ECharts and
 * flatpickr are loaded only when the dashboard opens, so other screens stay light.
 */
export class MedsosDashboard extends Component {
    static template = "medsos.Dashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.presets = PRESETS;
        const today = new Date();
        this.state = useState({
            loading: true,
            data: null,
            preset: "30",
            dateFrom: this._iso(this._addDays(today, -29)),
            dateTo: this._iso(today),
            platformId: false,
            accountId: false,
        });
        this.refs = {
            trend: useRef("chartTrend"),
            platform: useRef("chartPlatform"),
            bestTime: useRef("chartBestTime"),
            category: useRef("chartCategory"),
            sentiment: useRef("chartSentiment"),
        };
        this.rootRef = useRef("root");
        this.rangeRef = useRef("dateRange");
        this.charts = {};
        this.picker = null;
        this.resizeObserver = null;

        onWillStart(async () => {
            await Promise.all([
                loadJS(`${LIB}/echarts/echarts.min.js`),
                loadJS(`${LIB}/flatpickr/flatpickr.min.js`),
                loadCSS(`${LIB}/flatpickr/flatpickr.min.css`),
            ]);
            await this.loadData();
        });
        onMounted(() => {
            this.renderCharts();
            this.initPicker();
            if (window.ResizeObserver && this.rootRef.el) {
                this.resizeObserver = new ResizeObserver(() => {
                    Object.values(this.charts).forEach((chart) => chart.resize());
                });
                this.resizeObserver.observe(this.rootRef.el);
            }
        });
        onPatched(() => this.renderCharts());
        onWillUnmount(() => {
            this.resizeObserver?.disconnect();
            Object.values(this.charts).forEach((chart) => chart.dispose());
            this.charts = {};
            this.picker?.destroy();
        });
    }

    // ── Data ────────────────────────────────────────────────────────
    async loadData() {
        const first = !this.state.data;
        if (first) {
            this.state.loading = true;
        }
        try {
            this.state.data = await this.orm.call("medsos.dashboard", "get_dashboard_data", [], {
                date_from: this.state.dateFrom,
                date_to: this.state.dateTo,
                platform_id: this.state.platformId || false,
                account_id: this.state.accountId || false,
            });
        } finally {
            this.state.loading = false;
        }
    }

    // ── Filters ─────────────────────────────────────────────────────
    initPicker() {
        if (!window.flatpickr || this.picker || !this.rangeRef.el) {
            return;
        }
        this.picker = window.flatpickr(this.rangeRef.el, {
            mode: "range",
            dateFormat: "Y-m-d",
            altInput: true,
            altFormat: "d/m/Y",
            altInputClass: "o_medsos_date_input",
            locale: { rangeSeparator: " → " },
            defaultDate: [this.state.dateFrom, this.state.dateTo],
            maxDate: "today",
            onChange: (dates) => {
                if (dates.length === 2) {
                    this.state.preset = false;
                    this.state.dateFrom = this._iso(dates[0]);
                    this.state.dateTo = this._iso(dates[1]);
                    this.loadData();
                }
            },
        });
    }

    onPreset(preset) {
        const today = new Date();
        this.state.preset = preset.key;
        this.state.dateFrom = this._iso(this._addDays(today, 1 - preset.days));
        this.state.dateTo = this._iso(today);
        this.picker?.setDate([this.state.dateFrom, this.state.dateTo]);
        this.loadData();
    }

    onChangePlatform(ev) {
        this.state.platformId = parseInt(ev.target.value) || false;
        const account = this.accountOptions.find((a) => a.id === this.state.accountId);
        if (!account) {
            this.state.accountId = false;
        }
        this.loadData();
    }

    onChangeAccount(ev) {
        this.state.accountId = parseInt(ev.target.value) || false;
        this.loadData();
    }

    get accountOptions() {
        const accounts = this.state.data?.accounts || [];
        return this.state.platformId
            ? accounts.filter((a) => a.platform_id === this.state.platformId)
            : accounts;
    }

    get periodLabel() {
        return `${this._fmtDate(this.state.dateFrom)} → ${this._fmtDate(this.state.dateTo)}`;
    }

    // ── Navigation ──────────────────────────────────────────────────
    _filterDomain(withPeriod = true) {
        const data = this.state.data;
        const domain = [];
        if (withPeriod) {
            domain.push(["published_date", ">=", data.utc_from], ["published_date", "<", data.utc_to]);
        }
        if (data.platform_id) {
            domain.push(["platform_id", "=", data.platform_id]);
        }
        if (data.account_id) {
            domain.push(["account_id", "=", data.account_id]);
        }
        return domain;
    }

    openPosts(name, extraDomain = [], withPeriod = true) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: "medsos.post",
            views: [[false, "list"], [false, "form"]],
            domain: [...this._filterDomain(withPeriod), ...extraDomain],
            target: "current",
        });
    }

    onClickKpi(kpi) {
        if (kpi === "followers") {
            const domain = [["state", "!=", "disabled"]];
            if (this.state.data.platform_id) {
                domain.push(["platform_id", "=", this.state.data.platform_id]);
            }
            if (this.state.data.account_id) {
                domain.push(["id", "=", this.state.data.account_id]);
            }
            this.action.doAction({
                type: "ir.actions.act_window",
                name: _t("Accounts"),
                res_model: "medsos.account",
                views: [[false, "kanban"], [false, "list"], [false, "form"]],
                domain,
                target: "current",
            });
            return;
        }
        this.openPosts(_t("Published Posts"), [["state", "=", "published"]]);
    }

    onClickQueue(state) {
        const names = {
            scheduled: _t("Scheduled Posts"),
            publishing: _t("Publishing Posts"),
            failed: _t("Failed Posts"),
            draft: _t("Draft Posts"),
        };
        this.openPosts(names[state], [["state", "=", state]], false);
    }

    get youtubeLatestLabel() {
        const panel = this.state.data.youtube;
        return _t("The latest %(shown)s of %(total)s videos.", {
            shown: panel.videos.length,
            total: panel.published,
        });
    }

    openAccount(accountId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "medsos.account",
            res_id: accountId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openYoutubePosts() {
        this.openPosts(_t("YouTube Videos"), [["state", "=", "published"], ["platform_code", "=", "youtube"]]);
    }

    openPost(postId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "medsos.post",
            res_id: postId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    // ── Charts ──────────────────────────────────────────────────────
    _chart(key) {
        const el = this.refs[key].el;
        if (!el) {
            this.charts[key]?.dispose();
            delete this.charts[key];
            return null;
        }
        let chart = this.charts[key];
        if (chart && chart.getDom() !== el) {
            chart.dispose();
            chart = null;
        }
        if (!chart) {
            chart = window.echarts.init(el);
            this.charts[key] = chart;
        }
        return chart;
    }

    renderCharts() {
        if (!this.state.data || !window.echarts) {
            return;
        }
        this.renderTrend();
        this.renderPlatform();
        this.renderBestTime();
        this.renderCategory();
        this.renderSentiment();
    }

    renderTrend() {
        const chart = this._chart("trend");
        if (!chart) {
            return;
        }
        const { labels, reach, engagement, posts } = this.state.data.trend;
        chart.setOption({
            tooltip: { ...TOOLTIP, trigger: "axis" },
            legend: {
                data: [_t("Engagement"), _t("Reach"), _t("Posts")],
                top: 0,
                right: 0,
                textStyle: { color: MUTED, fontSize: 11 },
                itemWidth: 12,
                itemHeight: 12,
            },
            grid: { left: 50, right: 50, top: 36, bottom: 30 },
            xAxis: {
                type: "category",
                data: labels,
                axisLine: { lineStyle: { color: "#e5e7eb" } },
                axisLabel: { color: MUTED, fontSize: 11 },
            },
            yAxis: [
                {
                    type: "value",
                    minInterval: 1,
                    axisLabel: { color: MUTED, fontSize: 11, formatter: (v) => this.fmtShort(v) },
                    splitLine: { lineStyle: { color: GRID } },
                },
                {
                    type: "value",
                    minInterval: 1,
                    axisLabel: { color: MUTED, fontSize: 11, formatter: (v) => this.fmtShort(v) },
                    splitLine: { show: false },
                },
            ],
            series: [
                {
                    name: _t("Engagement"),
                    type: "bar",
                    data: engagement,
                    barMaxWidth: 32,
                    itemStyle: {
                        color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                            { offset: 0, color: PRIMARY },
                            { offset: 1, color: PRIMARY_LIGHT },
                        ]),
                        borderRadius: [4, 4, 0, 0],
                    },
                },
                {
                    name: _t("Reach"),
                    type: "line",
                    yAxisIndex: 1,
                    data: reach,
                    smooth: true,
                    symbol: "circle",
                    symbolSize: 6,
                    lineStyle: { color: "#059669", width: 2 },
                    itemStyle: { color: "#34d399" },
                    areaStyle: {
                        color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                            { offset: 0, color: "rgba(5,150,105,0.18)" },
                            { offset: 1, color: "rgba(5,150,105,0.01)" },
                        ]),
                    },
                },
                {
                    name: _t("Posts"),
                    type: "line",
                    data: posts,
                    step: "middle",
                    symbol: "none",
                    lineStyle: { color: "#f59e0b", width: 1.5, type: "dashed" },
                    itemStyle: { color: "#f59e0b" },
                },
            ],
        }, true);
    }

    renderPlatform() {
        const chart = this._chart("platform");
        if (!chart) {
            return;
        }
        const rows = this.state.data.by_platform;
        chart.setOption({
            tooltip: {
                ...TOOLTIP,
                trigger: "item",
                formatter: (p) => {
                    const row = rows[p.dataIndex];
                    return `${p.marker} <b>${row.name}</b><br/>` +
                        `${_t("Engagement")}: <b>${this.fmt(row.engagement)}</b> (${p.percent}%)<br/>` +
                        `${_t("Reach")}: ${this.fmt(row.reach)}<br/>` +
                        `${_t("Posts")}: ${row.posts}<br/>` +
                        `${_t("Engagement Rate")}: ${this.fmtPct(row.engagement_rate)}`;
                },
            },
            legend: {
                orient: "vertical",
                right: 0,
                top: "middle",
                textStyle: { color: MUTED, fontSize: 11 },
                itemWidth: 12,
                itemHeight: 12,
            },
            series: [{
                type: "pie",
                radius: ["50%", "75%"],
                center: ["38%", "50%"],
                avoidLabelOverlap: true,
                itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 4 },
                label: { show: false },
                data: rows.map((r) => ({ name: r.name, value: r.engagement, itemStyle: { color: r.color } })),
            }],
        }, true);
    }

    renderBestTime() {
        const chart = this._chart("bestTime");
        if (!chart) {
            return;
        }
        const { cells, max } = this.state.data.best_time;
        const days = this.weekdays;
        const hours = [...Array(24).keys()].map((h) => String(h).padStart(2, "0"));
        chart.setOption({
            tooltip: {
                ...TOOLTIP,
                formatter: (p) => {
                    const [hour, day, avg, count, rate] = p.data;
                    return `<b>${days[day]} ${hours[hour]}:00</b><br/>` +
                        `${_t("Avg. engagement per post")}: <b>${this.fmt(avg)}</b><br/>` +
                        `${_t("Posts")}: ${count}<br/>` +
                        `${_t("Engagement Rate")}: ${this.fmtPct(rate)}`;
                },
            },
            grid: { left: 44, right: 10, top: 10, bottom: 30 },
            xAxis: {
                type: "category",
                data: hours,
                splitArea: { show: true },
                axisLabel: { color: MUTED, fontSize: 10, interval: 1 },
                axisLine: { lineStyle: { color: "#e5e7eb" } },
            },
            yAxis: {
                type: "category",
                data: days,
                inverse: true,
                splitArea: { show: true },
                axisLabel: { color: MUTED, fontSize: 11 },
                axisLine: { lineStyle: { color: "#e5e7eb" } },
            },
            visualMap: {
                show: false,
                min: 0,
                max: max || 1,
                dimension: 2,
                inRange: { color: ["#ede9fe", PRIMARY_LIGHT, PRIMARY] },
            },
            series: [{
                type: "heatmap",
                data: cells,
                itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 3 },
                emphasis: { itemStyle: { shadowBlur: 6, shadowColor: "rgba(0,0,0,0.25)" } },
            }],
        }, true);
    }

    renderCategory() {
        const chart = this._chart("category");
        if (!chart) {
            return;
        }
        const rows = [...this.state.data.by_category].reverse();
        chart.setOption({
            tooltip: {
                ...TOOLTIP,
                trigger: "axis",
                axisPointer: { type: "shadow" },
                formatter: (params) => {
                    const row = rows[params[0].dataIndex];
                    return `<b>${row.name}</b><br/>` +
                        `${_t("Engagement")}: <b>${this.fmt(row.engagement)}</b><br/>` +
                        `${_t("Reach")}: ${this.fmt(row.reach)}<br/>` +
                        `${_t("Posts")}: ${row.posts}<br/>` +
                        `${_t("Engagement Rate")}: ${this.fmtPct(row.engagement_rate)}`;
                },
            },
            grid: { left: 10, right: 40, top: 10, bottom: 10, containLabel: true },
            xAxis: {
                type: "value",
                minInterval: 1,
                axisLabel: { color: MUTED, fontSize: 11, formatter: (v) => this.fmtShort(v) },
                splitLine: { lineStyle: { color: GRID } },
            },
            yAxis: {
                type: "category",
                data: rows.map((r) => r.name),
                axisLabel: { color: MUTED, fontSize: 11, width: 120, overflow: "truncate" },
                axisLine: { lineStyle: { color: "#e5e7eb" } },
            },
            series: [{
                type: "bar",
                data: rows.map((r) => r.engagement),
                barMaxWidth: 22,
                itemStyle: {
                    color: new window.echarts.graphic.LinearGradient(0, 0, 1, 0, [
                        { offset: 0, color: PRIMARY_LIGHT },
                        { offset: 1, color: PRIMARY },
                    ]),
                    borderRadius: [0, 4, 4, 0],
                },
                label: {
                    show: true,
                    position: "right",
                    color: MUTED,
                    fontSize: 10,
                    formatter: (p) => this.fmtShort(p.value),
                },
            }],
        }, true);
    }

    renderSentiment() {
        const chart = this._chart("sentiment");
        if (!chart) {
            return;
        }
        const counts = this.state.data.sentiment;
        const labels = { positive: _t("Positive"), neutral: _t("Neutral"), negative: _t("Negative") };
        chart.setOption({
            tooltip: { ...TOOLTIP, trigger: "item", formatter: "{b}: <b>{c}</b> ({d}%)" },
            legend: {
                bottom: 0,
                textStyle: { color: MUTED, fontSize: 11 },
                itemWidth: 12,
                itemHeight: 12,
            },
            series: [{
                type: "pie",
                radius: ["50%", "75%"],
                center: ["50%", "45%"],
                itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 4 },
                label: { show: false },
                data: Object.keys(labels).map((key) => ({
                    name: labels[key],
                    value: counts[key],
                    itemStyle: { color: SENTIMENT_COLORS[key] },
                })),
            }],
        }, true);
    }

    // ── Template helpers ────────────────────────────────────────────
    get weekdays() {
        // Monday first, names in the user's language.
        const fmt = new Intl.DateTimeFormat(this.locale, { weekday: "short" });
        return [...Array(7).keys()].map((i) => fmt.format(new Date(2024, 0, 1 + i)));
    }

    get bestTimeLabel() {
        const best = this.state.data.best_time.best;
        if (!best) {
            return "";
        }
        return `${this.weekdays[best[1]]} ${String(best[0]).padStart(2, "0")}:00`;
    }

    // ── Plan of the customer ────────────────────────────────────────
    get planUsage() {
        const { plan } = this.state.data;
        return [
            ["ai", _t("AI generations this month")],
            ["accounts", _t("Accounts")],
            ["users", _t("Users")],
        ].map(([key, label]) => {
            const [used, max] = plan[key];
            return {
                key,
                label,
                max,
                text: max ? `${used} / ${max}` : `${used}`,
                percent: max ? Math.min(100, Math.round((used / max) * 100)) : 0,
                full: max && used >= max,
            };
        });
    }

    get planDate() {
        const { state, date_end: date, days_left: days } = this.state.data.plan;
        if (!date) {
            return "";
        }
        if (state === "expired") {
            return _t("Ended on %s. Renew to continue.", date);
        }
        return days <= 7 ? _t("Valid until %(date)s, %(days)s days left", { date, days }) : _t("Valid until %s", date);
    }

    get planWarning() {
        const { date_end: date, days_left: days } = this.state.data.plan;
        return Boolean(date) && days <= 7;
    }

    get accountsLabel() {
        const count = this.state.data.kpi.accounts;
        return count === 1 ? _t("1 account") : _t("%(count)s accounts", { count });
    }

    get sentimentTotal() {
        const s = this.state.data.sentiment;
        return s.positive + s.neutral + s.negative;
    }

    get locale() {
        return (user.lang || "en-US").replace("_", "-");
    }

    deltaClass(value) {
        if (value === null || value === undefined) {
            return "o_medsos_delta_none";
        }
        return value >= 0 ? "o_medsos_delta_up" : "o_medsos_delta_down";
    }

    deltaLabel(value) {
        if (value === null || value === undefined) {
            return _t("no previous data");
        }
        const arrow = value >= 0 ? "▲" : "▼";
        return `${arrow} ${Math.abs(value).toFixed(1)}%`;
    }

    fmt(value) {
        return new Intl.NumberFormat(this.locale).format(value || 0);
    }

    fmtShort(value) {
        return new Intl.NumberFormat(this.locale, { notation: "compact", maximumFractionDigits: 1 })
            .format(value || 0);
    }

    fmtPct(value) {
        return `${(value || 0).toFixed(2)}%`;
    }

    _fmtDate(iso) {
        const [y, m, d] = iso.split("-");
        return `${d}/${m}/${y}`;
    }

    _iso(d) {
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    }

    _addDays(d, days) {
        const result = new Date(d);
        result.setDate(result.getDate() + days);
        return result;
    }
}

registry.category("actions").add("medsos_dashboard", MedsosDashboard);
