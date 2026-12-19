import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadJS } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";
import { formatFloat, formatInteger } from "@web/views/fields/formatters";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import {
    Component,
    onMounted,
    onPatched,
    onWillStart,
    onWillUnmount,
    onWillUpdateProps,
    useRef,
    useState,
} from "@odoo/owl";

const COLORS = ["#71639e", "#0d9488", "#d97706", "#2563eb", "#db2777", "#65a30d"];
const MUTED = "#6b7280";
const TOOLTIP = {
    backgroundColor: "#1f2937e6",
    borderColor: "#1f2937",
    textStyle: { color: "#fff", fontSize: 12 },
};

/**
 * Analytics tab of a generated content: KPIs, growth of every published post, split of the
 * interactions and a table of the posts. Data comes from medsos.generated.get_analytics_data;
 * ECharts is loaded only when the tab is opened.
 */
export class MedsosAnalyticsPanel extends Component {
    static template = "medsos.AnalyticsPanel";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null, metric: "visibility" });
        this.rootRef = useRef("root");
        this.refs = { trend: useRef("chartTrend"), split: useRef("chartSplit") };
        this.charts = {};

        onWillStart(() =>
            Promise.all([
                loadJS("/medsos/static/lib/echarts/echarts.min.js"),
                this.loadData(this.props.record.resId),
            ])
        );
        onWillUpdateProps((nextProps) => this.loadData(nextProps.record.resId));
        onMounted(() => {
            this.renderCharts();
            this.resizeObserver = new ResizeObserver(() =>
                Object.values(this.charts).forEach((chart) => chart.resize())
            );
            this.resizeObserver.observe(this.rootRef.el);
        });
        onPatched(() => this.renderCharts());
        onWillUnmount(() => {
            this.resizeObserver?.disconnect();
            Object.values(this.charts).forEach((chart) => chart.dispose());
        });
    }

    async loadData(resId) {
        this.state.data = resId
            ? await this.orm.call("medsos.generated", "get_analytics_data", [[resId]])
            : null;
    }

    // ── Values of the template ──────────────────────────────────────
    int(value) {
        return formatInteger(value);
    }

    rate(value) {
        return `${formatFloat(value, { digits: [16, 1] })}%`;
    }

    get visibilityLabel() {
        return {
            views: _t("Views"),
            impressions: _t("Impressions"),
            reach: _t("Reach"),
        }[this.state.data.visibility_field];
    }

    get kpis() {
        const { totals, rate, posts, visibility_field: field } = this.state.data;
        const cards = [
            {
                key: "visibility",
                label: this.visibilityLabel,
                icon: "fa-eye",
                color: "#71639e",
                background: "#f0eff5",
                value: this.int(totals[field]),
                sub:
                    posts.length > 1
                        ? _t("from %s posts", posts.length)
                        : _t("from 1 post"),
            },
        ];
        if (field !== "reach") {
            const reported = totals.reach > 0 || !totals[field];
            cards.push({
                key: "reach",
                label: _t("Reach"),
                icon: "fa-users",
                color: "#2563eb",
                background: "#eff6ff",
                value: reported ? this.int(totals.reach) : "—",
                sub: reported ? _t("people reached") : _t("not reported"),
            });
        }
        cards.push(
            {
                key: "engagement",
                label: _t("Engagement"),
                icon: "fa-heart",
                color: "#db2777",
                background: "#fdf2f8",
                value: this.int(totals.engagement),
                sub: _t("total interactions"),
            },
            {
                key: "rate",
                label: _t("Engagement Rate"),
                icon: "fa-line-chart",
                color: "#059669",
                background: "#ecfdf5",
                value: totals[field] ? this.rate(rate) : "—",
                sub: posts.length > 1 ? _t("avg. of posts with interactions") : _t("engagement / audience"),
            }
        );
        return cards;
    }

    get split() {
        const { totals } = this.state.data;
        return [
            { key: "likes", label: _t("Likes"), value: totals.likes, color: COLORS[0] },
            { key: "comments", label: _t("Comments"), value: totals.comments, color: COLORS[1] },
            { key: "shares", label: _t("Shares"), value: totals.shares, color: COLORS[2] },
            { key: "saves", label: _t("Saves"), value: totals.saves, color: COLORS[3] },
        ];
    }

    get hasInteractions() {
        return this.split.some((item) => item.value);
    }

    barWidth(post) {
        const max = Math.max(...this.state.data.posts.map((p) => p.visibility), 1);
        return `width: ${Math.round((post.visibility / max) * 100)}%`;
    }

    openPost(post) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "medsos.post",
            res_id: post.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    // ── Charts ──────────────────────────────────────────────────────
    _chart(key) {
        const el = this.refs[key].el;
        if (this.charts[key] && this.charts[key].getDom() !== el) {
            this.charts[key].dispose();
            delete this.charts[key];
        }
        if (el && !this.charts[key]) {
            this.charts[key] = window.echarts.init(el);
        }
        return this.charts[key];
    }

    renderCharts() {
        this.renderTrend();
        this.renderSplit();
    }

    renderTrend() {
        const chart = this._chart("trend");
        if (!chart) {
            return;
        }
        const { posts } = this.state.data;
        const single = posts.length === 1;
        chart.setOption(
            {
                color: COLORS,
                tooltip: { ...TOOLTIP, trigger: "axis" },
                legend: {
                    show: !single,
                    type: "scroll",
                    bottom: 0,
                    left: 0,
                    icon: "circle",
                    itemWidth: 8,
                    itemHeight: 8,
                    textStyle: { color: MUTED, fontSize: 11 },
                },
                grid: { left: 8, right: 16, top: 12, bottom: single ? 4 : 32, containLabel: true },
                xAxis: {
                    type: "time",
                    axisLine: { lineStyle: { color: "#e5e7eb" } },
                    axisTick: { show: false },
                    axisLabel: { color: MUTED, fontSize: 11, hideOverlap: true, formatter: "{d}/{M}" },
                    minInterval: 24 * 3600 * 1000,
                },
                yAxis: {
                    type: "value",
                    minInterval: 1,
                    axisLabel: { color: MUTED, fontSize: 11 },
                    splitLine: { lineStyle: { color: "#f3f4f6" } },
                },
                series: posts.map((post) => ({
                    name: post.label,
                    type: "line",
                    data: post.trend.map((point) => [point.date, point[this.state.metric]]),
                    symbolSize: 7,
                    lineStyle: { width: 2 },
                    areaStyle: single ? { opacity: 0.12 } : undefined,
                })),
            },
            true
        );
    }

    renderSplit() {
        const chart = this._chart("split");
        if (!chart) {
            return;
        }
        chart.setOption(
            {
                tooltip: { ...TOOLTIP, trigger: "item", formatter: "{b}: {c} ({d}%)" },
                title: {
                    text: this.int(this.state.data.totals.engagement),
                    subtext: _t("interactions"),
                    left: "center",
                    top: "center",
                    itemGap: 2,
                    textStyle: { fontSize: 22, fontWeight: 700, color: "#1f2937" },
                    subtextStyle: { fontSize: 11, color: MUTED },
                },
                series: [
                    {
                        type: "pie",
                        radius: ["66%", "92%"],
                        label: { show: false },
                        itemStyle: { borderColor: "#fff", borderWidth: 2 },
                        data: this.split
                            .filter((item) => item.value)
                            .map((item) => ({
                                name: item.label,
                                value: item.value,
                                itemStyle: { color: item.color },
                            })),
                    },
                ],
            },
            true
        );
    }
}

registry.category("view_widgets").add("medsos_analytics_panel", {
    component: MedsosAnalyticsPanel,
});
