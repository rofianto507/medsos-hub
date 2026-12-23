/** @odoo-module **/
import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

const HASHTAG_RE = /(?<![\p{L}\p{N}_])#[\p{L}\p{N}_]+/gu;

/**
 * Preview of "Generate Content": the caption variants of one platform as cards. A caption is edited
 * right in its card, and the rules of the platform (length, hashtags, media) are checked while typing.
 */
export class MedsosVariantCards extends Component {
    static template = "medsos.VariantCards";
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ platformId: false });
    }

    get allLines() {
        return this.props.record.data[this.props.name].records;
    }

    /** One entry per platform, in the order of the lines: [{id, name, lines, selected, warnings}] */
    get platforms() {
        const byId = new Map();
        for (const line of this.allLines) {
            const platform = line.data.platform_id;
            // many2one values are {id, display_name} in Odoo 19
            const id = platform.id ?? platform[0];
            const name = platform.display_name ?? platform[1];
            if (!byId.has(id)) {
                byId.set(id, { id, name, lines: [] });
            }
            byId.get(id).lines.push(line);
        }
        return [...byId.values()].map((platform) => ({
            ...platform,
            selected: platform.lines.filter((line) => line.data.include).length,
            warnings: platform.lines.filter((line) => line.data.include && this.problems(line).length).length,
        }));
    }

    get current() {
        const platforms = this.platforms;
        return platforms.find((p) => p.id === this.state.platformId) || platforms[0];
    }

    get lines() {
        return this.current ? this.current.lines : [];
    }

    get selectedCount() {
        return this.current ? this.current.selected : 0;
    }

    get warningCount() {
        return this.current ? this.current.warnings : 0;
    }

    platformIcon(id) {
        return `/web/image/medsos.platform/${id}/icon`;
    }

    selectPlatform(id) {
        this.state.platformId = id;
    }

    check(line) {
        const data = line.data;
        const caption = data.caption || "";
        const chars = caption.length;
        const limit = data.show_limit ? data.char_limit : 0;
        const tags = (caption.match(HASHTAG_RE) || []).length;
        const tagLimit = data.hashtag_limit;
        const media = data.media_ids.currentIds.length;
        return { chars, limit, tags, tagLimit, media, needsMedia: data.needs_media };
    }

    /** Rules shown under the caption: [{ok, text}] */
    rules(line) {
        const c = this.check(line);
        const rules = [];
        if (c.limit) {
            rules.push({
                ok: c.chars <= c.limit,
                text: _t("%(count)s / %(limit)s characters", { count: c.chars, limit: c.limit }),
            });
        } else {
            rules.push({ ok: true, text: _t("%s characters", c.chars) });
        }
        if (c.tagLimit) {
            rules.push({
                ok: c.tags <= c.tagLimit,
                text: _t("%(count)s / %(limit)s hashtags", { count: c.tags, limit: c.tagLimit }),
            });
        }
        if (c.needsMedia) {
            rules.push({
                ok: c.media > 0,
                text: c.media ? _t("%s media", c.media) : _t("Needs a photo or video"),
            });
        }
        return rules;
    }

    problems(line) {
        return this.rules(line).filter((rule) => !rule.ok);
    }

    thumbUrl(id) {
        return `/web/image/medsos.media/${id}/avatar_128`;
    }

    toggle(line) {
        line.update({ include: !line.data.include });
    }

    only(line) {
        for (const other of this.lines) {
            other.update({ include: other === line });
        }
    }

    onCaptionChange(line, ev) {
        line.update({ caption: ev.target.value });
    }

    async rewrite(line) {
        await this.props.record.save();
        const result = await this.orm.call("medsos.generate.wizard.line", "action_regenerate", [[line.resId]]);
        if (result) {
            await this.action.doAction(result);
        }
    }
}

registry.category("fields").add("medsos_variant_cards", {
    component: MedsosVariantCards,
    displayName: _t("Caption cards"),
    supportedTypes: ["one2many"],
});
