/** @odoo-module **/
import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * A selection field shown as buttons instead of a dropdown (wizard "Generate Image").
 * - style "swatch": one button per gradient; the colors come from the JSON field `swatches` of the record
 *   (list of {key, label, a, b});
 * - style "shape": one button per image format, with a small box of the same proportions;
 * - style "layout": one button per layout style, with a small drawing of it;
 * - style "pattern": one button per background pattern, with a small drawing of it;
 * - style "plain": one text button per choice.
 */
export class MedsosChoiceButtons extends Component {
    static template = "medsos.ChoiceButtons";
    static props = { ...standardFieldProps, style: { type: String, optional: true } };

    get style() {
        return this.props.style || "swatch";
    }

    get value() {
        return this.props.record.data[this.props.name];
    }

    get items() {
        if (this.style === "swatch") {
            return this.props.record.data.swatches || [];
        }
        const shapes = {
            square: { label: _t("Square"), hint: _t("Feed"), ratio: "1 / 1" },
            portrait: { label: _t("Portrait"), hint: _t("Feed 4:5"), ratio: "4 / 5" },
            story: { label: _t("Story"), hint: _t("Story / Reel"), ratio: "9 / 16" },
            landscape: { label: _t("Landscape"), hint: _t("Link preview"), ratio: "1.91 / 1" },
        };
        const selection = this.props.record.fields[this.props.name].selection || [];
        if (["plain", "layout", "pattern"].includes(this.style)) {
            return selection.map(([key, label]) => ({ key, label }));
        }
        return selection.map(([key, label]) => ({ key, ...(shapes[key] || { label, hint: "", ratio: "1 / 1" }) }));
    }

    select(key) {
        if (!this.props.readonly) {
            this.props.record.update({ [this.props.name]: key });
        }
    }
}

registry.category("fields").add("medsos_choice_buttons", {
    component: MedsosChoiceButtons,
    displayName: "Choice buttons",
    supportedTypes: ["selection"],
    extractProps: ({ options }) => ({ style: options.style }),
});
