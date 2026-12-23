/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

// A limit above this is not worth showing (e.g. 63,206 characters on Facebook).
const SHOWN_LIMIT_MAX = 5000;

/**
 * Many2many of platforms (wizard "Generate Content") shown as cards: the icon and name of each
 * platform plus the rules the AI follows for it (length, hashtags, media).
 */
export class MedsosPlatformPicker extends Component {
    static template = "medsos.PlatformPicker";
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ platforms: [] });
        onWillStart(async () => {
            this.state.platforms = await this.orm.searchRead(
                "medsos.platform",
                [],
                [
                    "name",
                    "icon",
                    "write_date",
                    "icon_class",
                    "brand_color",
                    "max_caption_length",
                    "max_hashtags",
                    "support_carousel",
                    "support_image",
                    "support_video",
                    "support_text_only",
                ]
            );
        });
    }

    get selectedIds() {
        return this.props.record.data[this.props.name].currentIds;
    }

    get allSelected() {
        return this.state.platforms.length > 0 && this.state.platforms.every((p) => this.isSelected(p));
    }

    isSelected(platform) {
        return this.selectedIds.includes(platform.id);
    }

    iconUrl(platform) {
        // the image set on the platform (Configuration > Platforms), when there is one
        if (!platform.icon) {
            return false;
        }
        return `/web/image/medsos.platform/${platform.id}/icon?unique=${encodeURIComponent(platform.write_date)}`;
    }

    rules(platform) {
        const rules = [];
        const limit = platform.max_caption_length;
        if (limit && limit <= SHOWN_LIMIT_MAX) {
            rules.push(_t("Max %s characters", limit.toLocaleString()));
        }
        if (platform.max_hashtags) {
            rules.push(
                platform.max_hashtags === 1
                    ? _t("1 hashtag")
                    : _t("Max %s hashtags", platform.max_hashtags)
            );
        }
        if (!platform.support_carousel) {
            rules.push(
                platform.support_video && !platform.support_image ? _t("Video only") : _t("1 media only")
            );
        } else if (!platform.support_text_only) {
            rules.push(_t("Needs a photo or video"));
        }
        return rules;
    }

    async toggle(platform) {
        if (this.props.readonly) {
            return;
        }
        const list = this.props.record.data[this.props.name];
        await list.addAndRemove(
            this.isSelected(platform) ? { remove: [platform.id] } : { add: [platform.id] }
        );
    }

    async toggleAll() {
        if (this.props.readonly) {
            return;
        }
        const list = this.props.record.data[this.props.name];
        const ids = this.state.platforms.map((p) => p.id);
        await list.addAndRemove(
            this.allSelected
                ? { remove: ids }
                : { add: ids.filter((id) => !this.selectedIds.includes(id)) }
        );
    }
}

export const medsosPlatformPicker = {
    component: MedsosPlatformPicker,
    displayName: _t("Platform cards"),
    supportedTypes: ["many2many"],
    relatedFields: [],
};

registry.category("fields").add("medsos_platform_picker", medsosPlatformPicker);
