/** @odoo-module **/
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { X2ManyField, x2ManyField } from "@web/views/fields/x2many/x2many_field";

/**
 * The media of a content:
 * - the dialog of a media is titled with the name of the media (instead of "Open: Media");
 * - a "Generate Image" tile next to "Add Media";
 * - deleting a media (button of the thumbnail or button of the dialog) asks for a confirmation.
 */
export class MedsosMediaX2Many extends X2ManyField {
    static template = "medsos.MediaX2Many";

    setup() {
        super.setup();
        this.dialogService = useService("dialog");
        this.orm = useService("orm");
        this.actionService = useService("action");
        const onDelete = this.activeActions.onDelete;
        if (onDelete) {
            this.activeActions.onDelete = (record) => this.confirmDelete(record, onDelete);
        }
    }

    /** "Generate Image" tile: saves the content first (the wizard needs it), then opens the wizard. */
    async onGenerateImage() {
        const record = this.props.record;
        if (!(await record.save())) {
            return;
        }
        const action = await this.orm.call("medsos.content", "action_open_image_wizard", [[record.resId]]);
        await this.actionService.doAction(action);
    }

    confirmDelete(record, callback) {
        this.dialogService.add(ConfirmationDialog, {
            title: _t("Delete Media"),
            body: _t(
                'Delete the media "%s"? It is removed from this content when you save it.',
                record.data.name || ""
            ),
            confirmLabel: _t("Delete"),
            confirm: () => callback(record),
            cancel: () => {},
        });
    }

    get rendererProps() {
        const props = super.rendererProps;
        const deleteRecord = props.deleteRecord;
        if (deleteRecord) {
            props.deleteRecord = (record) => this.confirmDelete(record, deleteRecord);
        }
        return props;
    }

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
