import { registry } from "@web/core/registry";
import { rpcBus } from "@web/core/network/rpc";
import { _t } from "@web/core/l10n/translation";

/**
 * Buttons that call an external service (AI, Facebook, ...) can take many seconds. Odoo only
 * disables the buttons meanwhile, so the page looks frozen. This service shows Odoo's own
 * "loading" screen (spinner + message) while such a call is running and removes it when the
 * server answers. The result is reported by the toast that the server returns.
 */
const SLOW_ACTIONS = {
    action_generate_preview: _t("Writing the captions with AI. This can take up to a minute..."),
    action_regenerate: _t("Rewriting the caption with AI..."),
    action_confirm: _t("Saving the posts. Publishing to the platform can take a moment..."),
    action_publish_now: _t("Publishing to the platform..."),
    action_fetch_insights: _t("Fetching insights and comments from the platform..."),
    action_analyze_comments: _t("Analyzing the comments with AI..."),
    action_test_connection: _t("Testing the connection..."),
    action_refresh_token: _t("Refreshing the access token..."),
    action_medsos_test_llm: _t("Testing the AI connection..."),
    action_medsos_load_models: _t("Loading the AI models..."),
};
// Show the screen only if the call lasts longer than this (ms): quick calls stay unnoticed.
const SHOW_AFTER = 400;

export const medsosSlowActionsService = {
    dependencies: ["ui"],
    start(env, { ui }) {
        const running = new Set();
        rpcBus.addEventListener("RPC:REQUEST", ({ detail }) => {
            const params = detail.data && detail.data.params;
            const ours = params && (String(params.model || "").startsWith("medsos.") || String(params.method || "").startsWith("action_medsos_"));
            if (!ours) {
                return;
            }
            const message = SLOW_ACTIONS[params.method];
            if (!message) {
                return;
            }
            running.add(detail.data);
            ui.block({ message: message.toString(), delay: SHOW_AFTER });
        });
        rpcBus.addEventListener("RPC:RESPONSE", ({ detail }) => {
            if (running.delete(detail.data)) {
                ui.unblock();
            }
        });
    },
};

registry.category("services").add("medsos_slow_actions", medsosSlowActionsService);
