/** @odoo-module **/
import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * Plays the uploaded video of a media in its form. The field holds the address of the file
 * (``video_url``); the browser's own player (HTML5 video) is used, as Odoo does in its file viewer.
 */
export class MedsosVideoPlayer extends Component {
    static template = "medsos.VideoPlayer";
    static props = { ...standardFieldProps };

    get src() {
        return this.props.record.data[this.props.name] || "";
    }

    get poster() {
        const id = this.props.record.resId;
        return id ? `/web/image/medsos.media/${id}/avatar_128` : "";
    }
}

registry.category("fields").add("medsos_video_player", {
    component: MedsosVideoPlayer,
    supportedTypes: ["char"],
});
