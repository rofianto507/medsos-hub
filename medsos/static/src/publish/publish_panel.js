import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { formatDateTime } from "@web/core/l10n/dates";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { Component, useState } from "@odoo/owl";

const { DateTime } = luxon;
const AVATAR_COLORS = ["#71639e", "#0d9488", "#b45309", "#2563eb", "#be185d", "#4d7c0f"];
const MAX_PREVIEW_MEDIA = 4;

/** Accounts selected in the wizard, in the order the server schedules them. */
function selectedAccounts(record) {
    const ids = new Set(record.data.account_ids.currentIds);
    return (record.data.panel_data?.accounts || []).filter((account) => ids.has(account.id));
}

/** Nothing is missing: the posts can be created. */
function isReady(record) {
    const { mode, scheduled_date, panel_data } = record.data;
    return (
        Boolean(panel_data) &&
        !panel_data.errors.length &&
        selectedAccounts(record).length > 0 &&
        (mode === "now" || Boolean(scheduled_date))
    );
}

/**
 * Wizard "Schedule / Publish": preview of the post on the left; accounts, mode, time and checks on
 * the right. Everything shown comes from the JSON field `panel_data` of the wizard.
 */
export class MedsosPublishPanel extends Component {
    static template = "medsos.PublishPanel";
    static components = { DateTimeInput };
    static props = { ...standardWidgetProps };

    setup() {
        this.state = useState({ expanded: false });
        this.modes = [
            { key: "schedule", icon: "fa-calendar", label: _t("Schedule"), hint: _t("Choose a date and time") },
            { key: "now", icon: "fa-paper-plane", label: _t("Publish Now"), hint: _t("Goes live right away") },
        ];
    }

    get record() {
        return this.props.record;
    }

    get data() {
        return this.record.data.panel_data;
    }

    get mode() {
        return this.record.data.mode;
    }

    // ── Preview ─────────────────────────────────────────────────────
    get previewAccount() {
        return this.selected[0];
    }

    get previewMedia() {
        return this.data.media.slice(0, MAX_PREVIEW_MEDIA);
    }

    get hiddenMedia() {
        return this.data.media.length - this.previewMedia.length;
    }

    mediaUrl(media) {
        // a video only has the small frame that was captured on upload
        return media.is_video
            ? `/web/image/medsos.media/${media.id}/avatar_128`
            : `/web/image/medsos.media/${media.id}/file/640x640`;
    }

    get isLongCaption() {
        return this.data.caption.length > 220 || this.data.caption.split("\n").length > 6;
    }

    get previewTime() {
        const date = this.record.data.scheduled_date;
        if (this.mode === "now") {
            return _t("Just now");
        }
        return date ? this.formatTime(date) : _t("Not scheduled yet");
    }

    // ── Accounts ────────────────────────────────────────────────────
    get selected() {
        return selectedAccounts(this.record);
    }

    get selectable() {
        return this.data.accounts.filter((account) => !account.blocked);
    }

    get allSelected() {
        return this.selected.length === this.selectable.length;
    }

    isSelected(account) {
        return this.selected.some((item) => item.id === account.id);
    }

    toggle(account) {
        if (!account.blocked) {
            const change = this.isSelected(account) ? "remove" : "add";
            this.record.data.account_ids.addAndRemove({ [change]: [account.id] });
        }
    }

    toggleAll() {
        const ids = (accounts) => accounts.map((account) => account.id);
        this.record.data.account_ids.addAndRemove(
            this.allSelected
                ? { remove: ids(this.selected) }
                : { add: ids(this.selectable.filter((account) => !this.isSelected(account))) }
        );
    }

    avatarUrl(account) {
        return `/web/image/medsos.account/${account.id}/avatar?unique=${account.stamp}`;
    }

    initials(account) {
        const words = account.name.trim().split(/\s+/).filter(Boolean);
        return words.slice(0, 2).map((word) => [...word][0].toUpperCase()).join("");
    }

    avatarStyle(account) {
        return `background: ${AVATAR_COLORS[account.id % AVATAR_COLORS.length]}`;
    }

    // ── Mode and time ───────────────────────────────────────────────
    setMode(mode) {
        this.record.update({ mode });
    }

    setDate(date) {
        this.record.update({ scheduled_date: date || false });
    }

    setInterval(ev) {
        const minutes = Math.max(0, parseInt(ev.target.value, 10) || 0);
        ev.target.value = minutes;
        this.record.update({ interval_minutes: minutes });
    }

    get quickTimes() {
        const now = DateTime.local().startOf("minute");
        return [
            { key: "hour", label: _t("In 1 hour"), date: now.plus({ hours: 1 }) },
            {
                key: "tomorrow",
                label: _t("Tomorrow 08:00"),
                date: now.plus({ days: 1 }).set({ hour: 8, minute: 0 }),
            },
        ];
    }

    // ── Best time ───────────────────────────────────────────────────
    get bestTime() {
        return this.record.data.best_time_data;
    }

    /** The suggestions of the server, each with its next occurrence. */
    get suggestions() {
        const now = DateTime.local().startOf("minute");
        return (this.bestTime?.suggestions || []).map((item) => {
            const anyDay = item.weekday === false;
            let date = now.set({ hour: item.hour, minute: 0 });
            if (!anyDay) {
                date = date.plus({ days: (item.weekday + 1 - date.weekday + 7) % 7 });
            }
            if (date <= now) {
                date = date.plus({ days: anyDay ? 1 : 7 });
            }
            const time = date.toFormat("HH:mm");
            return {
                key: `${item.weekday}-${item.hour}`,
                label: anyDay ? _t("Any day %s", time) : date.toFormat("cccc HH:mm"),
                detail: _t("%(average)s interactions/post · %(count)s posts", {
                    average: item.average,
                    count: item.posts,
                }),
                date,
            };
        });
    }

    get bestTimeSource() {
        return this.bestTime.scope === "accounts"
            ? _t("Based on the selected accounts, last 90 days")
            : _t("Based on all %s accounts, last 90 days", this.data.platform.name);
    }

    get bestTimeMissing() {
        const { count, needed } = this.bestTime;
        return count < needed
            ? _t("Suggestions from your own results appear after %(needed)s posts older than 48 hours (now: %(count)s).", { needed, count })
            : _t("No clear best time yet: at least two posts in the same hour are needed to compare.");
    }

    isQuickTime(item) {
        const date = this.record.data.scheduled_date;
        return Boolean(date) && date.toMillis() === item.date.toMillis();
    }

    formatTime(date) {
        return formatDateTime(date, { format: "ccc, d LLL yyyy HH:mm" });
    }

    /** When each account gets its post. */
    get timeline() {
        const { scheduled_date, interval_minutes } = this.record.data;
        if (this.mode !== "schedule" || !scheduled_date || this.selected.length < 2) {
            return [];
        }
        return this.selected.map((account, index) => ({
            account,
            time: this.formatTime(scheduled_date.plus({ minutes: (interval_minutes || 0) * index })),
        }));
    }

    // ── Checks ──────────────────────────────────────────────────────
    get warnings() {
        const warnings = this.selected
            .filter((account) => account.warning)
            .map((account) => `${account.name}: ${account.warning}`);
        const date = this.record.data.scheduled_date;
        if (this.mode === "schedule" && date && date < DateTime.local()) {
            warnings.unshift(_t("This time has already passed: the posts will be published right away."));
        }
        return warnings;
    }

    get missing() {
        if (!this.selected.length) {
            return _t("Select at least one account.");
        }
        if (this.mode === "schedule" && !this.record.data.scheduled_date) {
            return _t("Choose when to publish.");
        }
        return "";
    }

    get isReady() {
        return isReady(this.record);
    }
}

/** Main button of the wizard: says what will happen, and to how many posts. */
export class MedsosPublishButton extends Component {
    static template = "medsos.PublishButton";
    static props = { ...standardWidgetProps };

    get isReady() {
        return isReady(this.props.record);
    }

    get isNow() {
        return this.props.record.data.mode === "now";
    }

    get label() {
        const count = selectedAccounts(this.props.record).length;
        if (this.isNow) {
            return count > 1 ? _t("Publish %s Posts Now", count) : _t("Publish Now");
        }
        return count > 1 ? _t("Schedule %s Posts", count) : _t("Schedule Post");
    }

    confirm() {
        const { record } = this.props;
        return this.env.onClickViewButton({
            clickParams: { name: "action_confirm", type: "object" },
            getResParams: () => ({
                resModel: record.resModel,
                resId: record.resId,
                resIds: record.resIds,
                context: record.context,
                evalContext: record.evalContext,
            }),
        });
    }
}

registry.category("view_widgets").add("medsos_publish_panel", { component: MedsosPublishPanel });
registry.category("view_widgets").add("medsos_publish_button", { component: MedsosPublishButton });
