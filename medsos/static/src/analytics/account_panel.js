import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { useRef } from "@odoo/owl";
import { COLORS, MUTED, MedsosAnalyticsPanel, TOOLTIP } from "./analytics_panel";

const { DateTime } = luxon;
const AXIS_LINE = { lineStyle: { color: "#e5e7eb" } };
const VALUE_AXIS = {
    type: "value",
    axisLabel: { color: MUTED, fontSize: 11 },
    splitLine: { lineStyle: { color: "#f3f4f6" } },
};
// More posts than this: the chart starts on the newest ones and can be scrolled.
const VISIBLE_POSTS = 30;

/**
 * Statistics tab of an account. Data comes from get_analytics_data of medsos.account, for the
 * chosen period. YouTube: only the numbers it reports. LinkedIn: no numbers at all.
 */
export class MedsosAccountPanel extends MedsosAnalyticsPanel {
    static template = "medsos.AccountPanel";

    setup() {
        super.setup();
        this.state.metric = "engagement";
        this.state.days = 90;
        this.refs = {
            posts: useRef("chartPosts"),
            growth: useRef("chartGrowth"),
            bestTime: useRef("chartBestTime"),
        };
    }

    async loadData(resModel, resId) {
        const days = this.state.days;
        const data = resId ? await this.orm.call(resModel, "get_analytics_data", [[resId]], { days }) : null;
        if (days === this.state.days) {
            this.state.data = data;
        }
    }

    setPeriod(days) {
        this.state.days = days;
        return this.loadData(this.props.record.resModel, this.props.record.resId);
    }

    // ── Values of the template ──────────────────────────────────────
    get periods() {
        return [
            { days: 30, label: _t("30 days") },
            { days: 90, label: _t("90 days") },
            { days: 0, label: _t("All") },
        ];
    }

    get kpis() {
        const { data } = this.state;
        const followers = {
            key: "followers",
            label: data.derived ? _t("Followers") : _t("Subscribers"),
            icon: "fa-users",
            color: "#2563eb",
            background: "#eff6ff",
            value: data.followers ? this.int(data.followers) : "—",
            sub: data.followers
                ? data.following
                    ? _t("following %s", this.int(data.following))
                    : _t("on the platform")
                : _t("not reported"),
        };
        const published = {
            key: "published",
            label: _t("Published"),
            icon: "fa-paper-plane",
            color: "#d97706",
            background: "#fffbeb",
            value: this.int(data.published),
            sub: data.media_count
                ? _t("%s in total on the platform", this.int(data.media_count))
                : _t("from Medsos Hub"),
        };
        if (!data.derived || !data.reports) {
            return [followers, published];
        }
        const rated = data.visibility > 0;
        return [
            followers,
            published,
            {
                key: "visibility",
                label: this.visibilityLabel,
                icon: "fa-eye",
                color: "#71639e",
                background: "#f0eff5",
                value: this.int(data.visibility),
                sub: data.published === 1 ? _t("from 1 post") : _t("from %s posts", data.published),
            },
            {
                key: "engagement",
                label: _t("Engagement"),
                icon: "fa-heart",
                color: "#db2777",
                background: "#fdf2f8",
                value: this.int(data.engagement),
                sub: _t("total interactions"),
            },
            {
                key: "rate",
                label: _t("Engagement Rate"),
                icon: "fa-line-chart",
                color: "#059669",
                background: "#ecfdf5",
                value: rated ? this.rate(data.rate) : "—",
                sub: {
                    reach: _t("interactions / reach"),
                    impressions: _t("interactions / impressions"),
                    views: _t("interactions / views"),
                }[data.visibility_field],
            },
        ];
    }

    get metrics() {
        return [
            { key: "engagement", label: _t("Engagement") },
            { key: "rate", label: _t("Engagement Rate") },
            { key: "visibility", label: this.visibilityLabel },
        ];
    }

    get topPosts() {
        const { posts, top_ids: ids } = this.state.data;
        return ids.map((id) => posts.find((post) => post.id === id));
    }

    get activity() {
        const { activity } = this.state.data;
        return [
            { key: "last", icon: "fa-history", label: _t("Last post"), value: activity.last_post || "—" },
            {
                key: "next",
                icon: "fa-calendar",
                label: _t("Next scheduled"),
                value: activity.next_post || "—",
                open: activity.next_id && (() => this.openPost({ id: activity.next_id })),
            },
            ...[
                ["scheduled", "fa-clock-o", _t("Scheduled")],
                ["draft", "fa-pencil", _t("Draft")],
                ["failed", "fa-exclamation-triangle", _t("Failed")],
            ].map(([key, icon, label]) => ({
                key,
                icon,
                label,
                value: this.int(activity[key]),
                danger: key === "failed" && activity.failed > 0,
                open: activity[key] && (() => this.openPosts(key, label)),
            })),
        ];
    }

    openPosts(state, label) {
        const { resId } = this.props.record;
        this.action.doAction({
            type: "ir.actions.act_window",
            name: label,
            res_model: "medsos.post",
            views: [[false, "list"], [false, "kanban"], [false, "form"]],
            domain: [["account_id", "=", resId], ["state", "=", state]],
            context: { default_account_id: resId },
        });
    }

    /** Change of the followers inside the period. */
    get growthChange() {
        const { growth } = this.state.data;
        const change = growth.length > 1 ? growth.at(-1)[1] - growth[0][1] : 0;
        return { value: change > 0 ? `+${this.int(change)}` : this.int(change), up: change > 0, down: change < 0 };
    }

    get growthStart() {
        const [first] = this.state.data.growth;
        return first && DateTime.fromISO(first[0]).toLocaleString(DateTime.DATE_MED);
    }

    get weekdays() {
        // Monday first, names in the user's language
        return [...Array(7).keys()].map((day) => DateTime.local(2024, 1, 1 + day).toFormat("ccc"));
    }

    get bestTimeLabel() {
        const cells = this.state.data.best_time.cells;
        const [hour, day] = cells.reduce((best, cell) => (cell[2] > best[2] ? cell : best));
        return `${this.weekdays[day]} ${String(hour).padStart(2, "0")}:00`;
    }

    comparisonWidth(rate) {
        const { rows, average } = this.state.data.comparison;
        return `width: ${(rate / Math.max(average, ...rows.map((row) => row.rate), 0.01)) * 100}%`;
    }

    // ── Charts ──────────────────────────────────────────────────────
    renderCharts() {
        if (!this.state.data) {
            return;
        }
        this.renderPosts();
        this.renderGrowth();
        this.renderBestTime();
    }

    /** One column per post, by publishing date. */
    renderPosts() {
        const chart = this._chart("posts");
        if (!chart) {
            return;
        }
        const { posts } = this.state.data;
        const { key, label } = this.metric;
        const format = (value) => (key === "rate" ? this.rate(value) : this.int(value));
        const scroll = posts.length > VISIBLE_POSTS;
        chart.setOption(
            {
                tooltip: {
                    ...TOOLTIP,
                    trigger: "axis",
                    axisPointer: { type: "shadow" },
                    confine: true,
                    formatter: ([item]) => {
                        const post = posts[item.dataIndex];
                        const caption = window.echarts.format.encodeHTML(post.caption.slice(0, 60));
                        return `<b>${caption}</b><br/>${post.date}<br/>${label}: <b>${format(post[key])}</b>`;
                    },
                },
                grid: { left: 8, right: 8, top: 24, bottom: scroll ? 34 : 4, containLabel: true },
                dataZoom: scroll
                    ? [{
                        type: "slider",
                        startValue: posts.length - VISIBLE_POSTS,
                        endValue: posts.length - 1,
                        height: 16,
                        bottom: 4,
                        showDetail: false,
                        brushSelect: false,
                    }]
                    : [],
                xAxis: {
                    type: "category",
                    data: posts.map((post) => post.day),
                    axisLine: AXIS_LINE,
                    axisTick: { show: false },
                    axisLabel: { color: MUTED, fontSize: 11, hideOverlap: true },
                },
                yAxis: {
                    ...VALUE_AXIS,
                    minInterval: key === "rate" ? 0 : 1,
                    axisLabel: { ...VALUE_AXIS.axisLabel, formatter: key === "rate" ? "{value}%" : undefined },
                },
                series: [
                    {
                        name: label,
                        type: "bar",
                        cursor: "pointer",
                        data: posts.map((post) => post[key]),
                        barMaxWidth: 36,
                        itemStyle: { color: COLORS[0], borderRadius: [4, 4, 0, 0] },
                        label: {
                            show: posts.length <= 12,
                            position: "top",
                            color: "#1f2937",
                            fontWeight: 600,
                            formatter: ({ value }) => format(value),
                        },
                    },
                ],
            },
            true
        );
        chart.off("click");
        chart.on("click", ({ dataIndex }) => this.openPost(posts[dataIndex]));
    }

    renderGrowth() {
        const chart = this._chart("growth");
        if (!chart) {
            return;
        }
        const { growth } = this.state.data;
        chart.setOption(
            {
                tooltip: { ...TOOLTIP, trigger: "axis", confine: true },
                grid: { left: 8, right: 16, top: 12, bottom: 4, containLabel: true },
                xAxis: {
                    type: "time",
                    minInterval: 24 * 3600 * 1000,
                    axisLine: AXIS_LINE,
                    axisTick: { show: false },
                    axisLabel: { color: MUTED, fontSize: 11, hideOverlap: true, formatter: "{d}/{M}" },
                },
                // followers move little: do not start the axis at zero
                yAxis: { ...VALUE_AXIS, minInterval: 1, scale: true },
                series: [
                    {
                        name: _t("Followers"),
                        type: "line",
                        // local midnight, so that the day is the same in every time zone
                        data: growth.map(([date, value]) => [`${date} 00:00:00`, value]),
                        showSymbol: growth.length <= 31,
                        symbolSize: 6,
                        lineStyle: { width: 2, color: COLORS[3] },
                        itemStyle: { color: COLORS[3] },
                        areaStyle: { color: COLORS[3], opacity: 0.1 },
                    },
                ],
            },
            true
        );
    }

    renderBestTime() {
        const chart = this._chart("bestTime");
        if (!chart) {
            return;
        }
        const { cells, max } = this.state.data.best_time;
        const days = this.weekdays;
        const hours = [...Array(24).keys()].map((hour) => String(hour).padStart(2, "0"));
        chart.setOption(
            {
                tooltip: {
                    ...TOOLTIP,
                    confine: true,
                    formatter: ({ data: [hour, day, average, count] }) =>
                        `<b>${days[day]} ${hours[hour]}:00</b><br/>` +
                        `${_t("Avg. engagement per post")}: <b>${average}</b><br/>${_t("Posts")}: ${count}`,
                },
                grid: { left: 4, right: 4, top: 4, bottom: 4, containLabel: true },
                xAxis: {
                    type: "category",
                    data: hours,
                    splitArea: { show: true },
                    axisTick: { show: false },
                    axisLine: AXIS_LINE,
                    axisLabel: { color: MUTED, fontSize: 10, hideOverlap: true },
                },
                yAxis: {
                    type: "category",
                    data: days,
                    inverse: true,
                    splitArea: { show: true },
                    axisTick: { show: false },
                    axisLine: AXIS_LINE,
                    axisLabel: { color: MUTED, fontSize: 11 },
                },
                visualMap: {
                    show: false,
                    min: 0,
                    max: max || 1,
                    dimension: 2,
                    inRange: { color: ["#ede9fe", "#a89cc8", "#71639e"] },
                },
                series: [
                    {
                        type: "heatmap",
                        data: cells,
                        itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 3 },
                    },
                ],
            },
            true
        );
    }
}

registry.category("view_widgets").add("medsos_account_panel", { component: MedsosAccountPanel });
