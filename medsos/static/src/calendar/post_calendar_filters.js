/** @odoo-module **/

import { browser } from "@web/core/browser/browser";
import { user } from "@web/core/user";
import { CalendarModel } from "@web/views/calendar/calendar_model";
import { CalendarSidePanel } from "@web/views/calendar/calendar_side_panel/calendar_side_panel";

const STATUSES = ["scheduled", "published", "failed", "draft", "publishing"];
const idOf = (value) => (Array.isArray(value) ? value[0] : value && (value.id ?? value));

export class MedsosPostCalendarModel extends CalendarModel {
    setup() {
        super.setup(...arguments);
        this.storageName = `medsos.calendar.filters.${user.userId}`;
        let stored = {};
        try {
            stored = JSON.parse(browser.localStorage.getItem(this.storageName)) || {};
        } catch {
            // unreadable value: start with everything shown
        }
        // Keep what is hidden, so that a new account is shown by default.
        this.hidden = {
            accounts: new Set(stored.accounts),
            states: new Set(stored.states),
            collapsed: new Set(stored.collapsed),
        };
    }

    async updateData(data) {
        const [accounts] = await Promise.all([
            this.orm.searchRead("medsos.account", [],
                ["name", "platform_id", "platform_has_icon", "avatar"],
                { context: { bin_size: true }, order: "platform_id, name" }),
            super.updateData(data),
        ]);
        data.accounts = accounts;
        data.allRecords = data.records;
        data.records = Object.fromEntries(
            Object.entries(data.allRecords).filter(([, { rawRecord }]) =>
                !this.hidden.accounts.has(idOf(rawRecord.account_id))
                && !this.hidden.states.has(rawRecord.state))
        );
    }

    /** Status buttons, counted among the posts of the shown accounts. */
    get statusFilters() {
        const records = Object.values(this.data.allRecords || {});
        const labels = new Map(this.fields.state.selection);
        return STATUSES.map((state) => ({
            state,
            label: labels.get(state),
            active: !this.hidden.states.has(state),
            count: records.filter(({ rawRecord }) =>
                rawRecord.state === state
                && !this.hidden.accounts.has(idOf(rawRecord.account_id))).length,
        })).filter((f) => f.state !== "publishing" || f.count || !f.active);
    }

    /** Accounts grouped by platform, with the number of posts of the period on screen. */
    get platformFilters() {
        const records = Object.values(this.data.allRecords || {});
        const platforms = new Map();
        for (const account of this.data.accounts || []) {
            const [platformId, platformName] = account.platform_id;
            if (!platforms.has(platformId)) {
                platforms.set(platformId, {
                    id: platformId,
                    name: platformName,
                    iconUrl: account.platform_has_icon
                        && `/web/image/medsos.platform/${platformId}/icon`,
                    collapsed: this.hidden.collapsed.has(platformId),
                    accounts: [],
                });
            }
            const own = records.filter(({ rawRecord }) => idOf(rawRecord.account_id) === account.id);
            platforms.get(platformId).accounts.push({
                id: account.id,
                name: account.name,
                avatarUrl: account.avatar && `/web/image/medsos.account/${account.id}/avatar`,
                active: !this.hidden.accounts.has(account.id),
                count: own.filter(({ rawRecord }) => !this.hidden.states.has(rawRecord.state)).length,
                failed: own.filter(({ rawRecord }) => rawRecord.state === "failed").length,
            });
        }
        return [...platforms.values()].map((platform) => ({
            ...platform,
            active: platform.accounts.every((a) => a.active),
            partial: platform.accounts.some((a) => a.active)
                && !platform.accounts.every((a) => a.active),
            count: platform.accounts.reduce((total, a) => total + a.count, 0),
        }));
    }

    get hasHiddenAccounts() {
        return (this.data.accounts || []).some((a) => this.hidden.accounts.has(a.id));
    }

    setAccountsShown(ids, shown) {
        for (const id of ids) {
            this.hidden.accounts[shown ? "delete" : "add"](id);
        }
        return this.applyFilters();
    }

    showOnlyAccount(accountId) {
        this.hidden.accounts = new Set(
            this.data.accounts.map((a) => a.id).filter((id) => id !== accountId));
        return this.applyFilters();
    }

    toggleState(state) {
        this.hidden.states[this.hidden.states.has(state) ? "delete" : "add"](state);
        return this.applyFilters();
    }

    togglePlatformList(platformId) {
        const { collapsed } = this.hidden;
        collapsed[collapsed.has(platformId) ? "delete" : "add"](platformId);
        this.saveFilters();
        this.notify();
    }

    saveFilters() {
        const { accounts, states, collapsed } = this.hidden;
        browser.localStorage.setItem(this.storageName, JSON.stringify(
            { accounts: [...accounts], states: [...states], collapsed: [...collapsed] }));
    }

    applyFilters() {
        this.saveFilters();
        return this.load();
    }
}

export class MedsosPostCalendarSidePanel extends CalendarSidePanel {
    static template = "medsos.PostCalendarSidePanel";

    toggleAccounts(accounts, ev) {
        this.props.model.setAccountsShown(accounts.map((a) => a.id), ev.target.checked);
    }
}
