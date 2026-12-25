/** @odoo-module **/

import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { calendarView } from "@web/views/calendar/calendar_view";
import { CalendarRenderer } from "@web/views/calendar/calendar_renderer";
import { CalendarCommonRenderer } from "@web/views/calendar/calendar_common/calendar_common_renderer";
import { CalendarCommonPopover } from "@web/views/calendar/calendar_common/calendar_common_popover";
import { onWillStart } from "@odoo/owl";
import { CalendarController } from "@web/views/calendar/calendar_controller";
import { MedsosPostCalendarModel, MedsosPostCalendarSidePanel } from "./post_calendar_filters";

// Posts in these states are history: they cannot be dragged to another date.
const LOCKED_STATES = ["publishing", "published", "cancelled"];
const idOf = (value) => (Array.isArray(value) ? value[0] : value && (value.id ?? value));
const nameOf = (value) => (Array.isArray(value) ? value[1] : (value && value.display_name) || "");

const POPOVER_FIELDS = [
    "content_id", "account_id", "platform_id", "platform_code", "platform_icon_class",
    "platform_has_icon", "post_type_label", "state", "caption", "media_ids", "display_date",
    "error_message", "external_url", "allows_derived_metrics", "reach", "engagement",
    "views", "likes", "comments",
];
const MAX_THUMBS = 3;

export class MedsosPostCalendarPopover extends CalendarCommonPopover {
    static subTemplates = {
        popover: "medsos.PostCalendarPopover",
        body: "medsos.PostCalendarPopoverBody",
        footer: "medsos.PostCalendarPopoverFooter",
    };

    setup() {
        super.setup();
        onWillStart(async () => {
            const [post] = await this.env.services.orm.read(
                this.props.model.resModel, [this.props.record.id], POPOVER_FIELDS);
            this.post = post;
        });
    }

    get heading() {
        return nameOf(this.post.content_id) || (this.post.caption || "").split("\n")[0]
            || nameOf(this.post.account_id);
    }
    get account() {
        return nameOf(this.post.account_id);
    }
    get platform() {
        return nameOf(this.post.platform_id);
    }
    get iconUrl() {
        return this.post.platform_has_icon
            && `/web/image/medsos.platform/${idOf(this.post.platform_id)}/icon`;
    }
    get stateLabel() {
        const state = this.props.model.fields.state.selection.find(([key]) => key === this.post.state);
        return state ? state[1] : this.post.state;
    }
    get thumbs() {
        return this.post.media_ids.slice(0, MAX_THUMBS);
    }
    get moreThumbs() {
        return Math.max(this.post.media_ids.length - MAX_THUMBS, 0);
    }
    get dateText() {
        return this.post.display_date && deserializeDateTime(this.post.display_date)
            .toLocaleString(luxon.DateTime.DATETIME_MED_WITH_WEEKDAY);
    }
    get canPublish() {
        // TikTok needs the privacy settings the user chooses in the post form.
        return ["draft", "scheduled", "failed"].includes(this.post.state)
            && this.post.platform_code !== "tiktok";
    }
    get viewLabel() {
        return _t("View on %s", this.platform);
    }

    onPublish() {
        // The popover closes as soon as the dialog opens: keep nothing tied to this component.
        const { orm, action, dialog } = this.env.services;
        const { resModel } = this.props.model;
        const id = this.props.record.id;
        const body = _t("Publish this post to %(account)s (%(platform)s) now?",
            { account: this.account, platform: this.platform });
        this.props.close();
        dialog.add(ConfirmationDialog, {
            title: _t("Publish Post"),
            body,
            confirmLabel: _t("Publish Now"),
            confirm: async () => {
                const result = await orm.call(resModel, "action_publish_now", [[id]]);
                await action.doAction(result);
            },
            cancel: () => {},
        });
    }
}

export class MedsosPostCalendarCommonRenderer extends CalendarCommonRenderer {
    static components = { ...CalendarCommonRenderer.components, Popover: MedsosPostCalendarPopover };
    static eventTemplate = "medsos.PostCalendarEvent";

    convertRecordToEvent(record) {
        const event = super.convertRecordToEvent(record);
        // A post is a moment: the one hour Odoo gives it must not spill into the next day.
        if (!record.start.hasSame(record.end, "day")) {
            event.end = record.start.endOf("day").toJSDate();
        }
        if (LOCKED_STATES.includes(record.rawRecord.state)) {
            event.editable = false;
        }
        return event;
    }

    onEventContent(arg) {
        const record = this.props.model.records[arg.event.id];
        if (!record) {
            return true;
        }
        const raw = record.rawRecord;
        const state = this.props.model.fields.state.selection.find(([key]) => key === raw.state);
        const account = nameOf(raw.account_id);
        const heading = nameOf(raw.content_id) || (raw.caption || "").split("\n")[0] || account;
        const coverId = idOf(raw.cover_media_id);
        const platformId = idOf(raw.platform_id);
        record.card = {
            heading,
            account,
            time: record.start.toFormat(this.timeFormat),
            tooltip: [heading, account, nameOf(raw.platform_id), state && state[1]]
                .filter(Boolean)
                .join(" · "),
            coverUrl: coverId && `/web/image/medsos.media/${coverId}/avatar_128`,
            iconUrl: raw.platform_has_icon && `/web/image/medsos.platform/${platformId}/icon`,
            iconClass: raw.platform_icon_class || "fa fa-share-alt",
        };
        return super.onEventContent(arg);
    }

    eventClassNames(args) {
        const classes = super
            .eventClassNames(args)
            .filter((name) => name !== "o_event_dot" && !name.startsWith("o_calendar_color_"));
        const record = this.props.model.records[args.event.id];
        if (record) {
            classes.push("o_medsos_event", `o_medsos_event_${record.rawRecord.state}`);
        }
        return classes;
    }

    onEventDidMount({ el, event }) {
        super.onEventDidMount({ el, event });
        const record = this.props.model.records[event.id];
        if (record?.card) {
            el.title = record.card.tooltip;
            el.querySelector(".fc-event-main").classList.remove("d-flex", "gap-1", "text-truncate");
        }
    }
}

export class MedsosPostCalendarRenderer extends CalendarRenderer {
    static components = {
        ...CalendarRenderer.components,
        day: MedsosPostCalendarCommonRenderer,
        week: MedsosPostCalendarCommonRenderer,
        month: MedsosPostCalendarCommonRenderer,
    };
}

export class MedsosPostCalendarController extends CalendarController {
    static components = {
        ...CalendarController.components,
        CalendarSidePanel: MedsosPostCalendarSidePanel,
    };
}

registry.category("views").add("medsos_post_calendar", {
    ...calendarView,
    Controller: MedsosPostCalendarController,
    Model: MedsosPostCalendarModel,
    Renderer: MedsosPostCalendarRenderer,
});
