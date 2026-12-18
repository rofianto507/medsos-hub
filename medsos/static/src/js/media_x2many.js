/** @odoo-module **/
import { registry } from "@web/core/registry";
import { X2ManyField, x2ManyField } from "@web/views/fields/x2many/x2many_field";

/**
 * The media of a content: the dialog of a media is titled with the name of the media
 * (instead of "Open: Media").
 */
export class MedsosMediaX2Many extends X2ManyField {
    async openRecord(record) {
        if (this.canOpenRecord) {
            return this._openRecord({
                record,
                context: this.props.context,
                readonly: this.props.readonly,
                title: record.data.name || undefined,
            });
        }
    }
}

registry.category("fields").add("medsos_media_x2many", {
    ...x2ManyField,
    component: MedsosMediaX2Many,
});
