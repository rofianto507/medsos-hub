import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadJS } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { formatInteger } from "@web/views/fields/formatters";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";

const PAGE_SIZE = 20;
const AVATAR_COLORS = ["#71639e", "#0d9488", "#b45309", "#2563eb", "#be185d", "#4d7c0f"];
const SENTIMENTS = [
    { key: "positive", label: _t("Positive"), color: "#10b981" },
    { key: "neutral", label: _t("Neutral"), color: "#9ca3af" },
    { key: "negative", label: _t("Negative"), color: "#ef4444" },
];

/**
 * Comments tab of a post: sentiment and AI summary on top, then the comments as a conversation.
 * Data comes from medsos.post.get_comments_data; platforms that do not allow derived metrics
 * (YouTube) only get the conversation.
 */
export class MedsosCommentsPanel extends Component {
    static template = "medsos.CommentsPanel";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ data: null, filter: "all", limit: PAGE_SIZE });
        this.rootRef = useRef("root");
        this.chartRef = useRef("chart");
        this.chart = null;

        onWillStart(() => loadJS("/medsos/static/lib/echarts/echarts.min.js"));
        // also reloads after Fetch Insights / Analyze Comments and when the pager changes the post
        useRecordObserver((record) =>
            this.loadData(record.resId, record.data.comments_fetched_date, record.data.comments_analyzed_date)
        );
        onMounted(() => {
            this.renderChart();
            this.resizeObserver = new ResizeObserver(() => this.chart?.resize());
            this.resizeObserver.observe(this.rootRef.el);
        });
        onPatched(() => this.renderChart());
        onWillUnmount(() => {
            this.resizeObserver?.disconnect();
            this.chart?.dispose();
        });
    }

    async loadData(resId) {
        const data = resId ? await this.orm.call("medsos.post", "get_comments_data", [[resId]]) : null;
        Object.assign(this.state, { data, filter: "all", limit: PAGE_SIZE });
    }

    int(value) {
        return formatInteger(value);
    }

    // ── Sentiment ───────────────────────────────────────────────────
    get sentiments() {
        const { comments } = this.state.data;
        const analyzed = comments.filter((c) => c.sentiment).length;
        return SENTIMENTS.map((item) => {
            const count = comments.filter((c) => c.sentiment === item.key).length;
            return { ...item, count, percent: analyzed ? Math.round((count / analyzed) * 100) : 0 };
        });
    }

    get hasSentiment() {
        return this.state.data.derived && this.state.data.comments.some((c) => c.sentiment);
    }

    sentimentOf(comment) {
        return SENTIMENTS.find((item) => item.key === comment.sentiment);
    }

    get pendingLabel() {
        const { pending } = this.state.data;
        return pending === 1
            ? _t("1 new comment is not analyzed yet. Click \"Analyze Comments\".")
            : _t("%s new comments are not analyzed yet. Click \"Analyze Comments\".", this.int(pending));
    }

    // ── Conversation ────────────────────────────────────────────────
    get filters() {
        const all = { key: "all", label: _t("All"), count: this.state.data.comments.length };
        return this.hasSentiment ? [all, ...this.sentiments] : [all];
    }

    setFilter(key) {
        Object.assign(this.state, { filter: key, limit: PAGE_SIZE });
    }

    /** Comments with their replies; with a sentiment filter every match stands on its own. */
    get threads() {
        const { comments } = this.state.data;
        if (this.state.filter !== "all") {
            return comments
                .filter((c) => c.sentiment === this.state.filter)
                .map((comment) => ({ comment, replies: [] }));
        }
        const ids = new Set(comments.map((c) => c.id));
        const repliesOf = {};
        for (const comment of comments) {
            if (ids.has(comment.parent_id)) {
                (repliesOf[comment.parent_id] ||= []).unshift(comment); // oldest first
            }
        }
        const collect = (id) => (repliesOf[id] || []).flatMap((c) => [c, ...collect(c.id)]);
        return comments
            .filter((c) => !ids.has(c.parent_id))
            .map((comment) => ({ comment, replies: collect(comment.id) }));
    }

    get visibleThreads() {
        return this.threads.slice(0, this.state.limit);
    }

    showMore() {
        this.state.limit += PAGE_SIZE;
    }

    initials(comment) {
        const words = (comment.author || "").trim().split(/\s+/).filter(Boolean);
        return words.slice(0, 2).map((word) => [...word][0].toUpperCase()).join("") || "?";
    }

    avatarStyle(comment) {
        const sum = [...(comment.author || "")].reduce((total, char) => total + char.codePointAt(0), 0);
        return `background: ${comment.author ? AVATAR_COLORS[sum % AVATAR_COLORS.length] : "#6b7280"}`;
    }

    // ── Chart ───────────────────────────────────────────────────────
    renderChart() {
        const el = this.chartRef.el;
        if (this.chart && this.chart.getDom() !== el) {
            this.chart.dispose();
            this.chart = null;
        }
        if (!el) {
            return;
        }
        this.chart ||= window.echarts.init(el);
        // the largest group is the headline of the chart
        const top = this.sentiments.reduce((best, item) => (item.count > best.count ? item : best));
        this.chart.setOption(
            {
                tooltip: {
                    trigger: "item",
                    formatter: "{b}: {c} ({d}%)",
                    backgroundColor: "#1f2937e6",
                    borderColor: "#1f2937",
                    textStyle: { color: "#fff", fontSize: 12 },
                },
                title: {
                    text: `${top.percent}%`,
                    subtext: top.label.toString(),
                    left: "center",
                    bottom: 4,
                    itemGap: 2,
                    textStyle: { fontSize: 26, fontWeight: 700, color: "#1f2937" },
                    subtextStyle: { fontSize: 12, color: "#6b7280" },
                },
                series: [
                    {
                        type: "pie",
                        startAngle: 180,
                        endAngle: 360,
                        center: ["50%", "88%"],
                        radius: ["110%", "160%"],
                        label: { show: false },
                        itemStyle: { borderColor: "#fff", borderWidth: 2 },
                        data: this.sentiments
                            .filter((item) => item.count)
                            .map((item) => ({
                                name: item.label.toString(),
                                value: item.count,
                                itemStyle: { color: item.color },
                            })),
                    },
                ],
            },
            true
        );
    }
}

registry.category("view_widgets").add("medsos_comments_panel", {
    component: MedsosCommentsPanel,
});
