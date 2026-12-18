/** @odoo-module **/
import { registry } from "@web/core/registry";
import { BinaryField, binaryField } from "@web/views/fields/binary/binary_field";

const THUMB_MAX_WIDTH = 640;
const FRAME_TIMEOUT_MS = 15000;

/**
 * Grab one frame of an uploaded video.
 * Resolves to {frame, duration}: frame is a base64 JPEG (without data: prefix) or false
 * when the browser cannot decode the video (e.g. HEVC/H.265 in Chrome).
 */
function captureVideoFrame(base64, mimetype) {
    return new Promise((resolve) => {
        const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], { type: mimetype }));
        const video = document.createElement("video");
        let done = false;
        const finish = (frame, reason) => {
            if (done) {
                return;
            }
            done = true;
            clearTimeout(timer);
            if (!frame) {
                console.warn("medsos: cannot capture a video thumbnail (" + reason + ")");
            }
            const duration = Number.isFinite(video.duration) ? Math.round(video.duration) : 0;
            URL.revokeObjectURL(url);
            video.removeAttribute("src");
            resolve({ frame, duration });
        };
        const draw = () => {
            if (!video.videoWidth) {
                return finish(false, "no video track decoded");
            }
            const scale = Math.min(1, THUMB_MAX_WIDTH / video.videoWidth);
            const canvas = document.createElement("canvas");
            canvas.width = Math.round(video.videoWidth * scale);
            canvas.height = Math.round(video.videoHeight * scale);
            canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
            finish(canvas.toDataURL("image/jpeg", 0.8).split(",")[1] || false, "empty canvas");
        };
        const timer = setTimeout(
            () => (video.readyState >= 2 ? draw() : finish(false, "timeout")),
            FRAME_TIMEOUT_MS
        );
        video.muted = true;
        video.playsInline = true;
        video.preload = "auto";
        video.onerror = () => finish(false, "unsupported format or codec");
        video.onseeked = draw;
        video.onloadeddata = () => {
            // Seek to a point that differs from the current time, otherwise no `seeked` fires.
            const duration = Number.isFinite(video.duration) ? video.duration : 0;
            const target = Math.max(0.1, Math.min(1, duration / 2));
            if (duration && target < duration) {
                video.currentTime = target;
            } else {
                draw();
            }
        };
        video.src = url;
    });
}

export class MedsosMediaFileField extends BinaryField {
    async update(vals) {
        await super.update(vals);
        if (vals.data && vals.type && vals.type.startsWith("video/")) {
            const { frame, duration } = await captureVideoFrame(vals.data, vals.type);
            const changes = { media_type: "video", avatar_128: frame };
            if (duration) {
                changes.duration = duration;
            }
            await this.props.record.update(changes);
            if (!frame) {
                this.notification.add(
                    "The browser could not read this video, so no thumbnail was created. " +
                        "The video itself is still saved.",
                    { type: "warning" }
                );
            }
        }
    }
}

registry.category("fields").add("medsos_media_file", {
    ...binaryField,
    component: MedsosMediaFileField,
});
