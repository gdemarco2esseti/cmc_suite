import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { formatMonetary } from "@web/views/fields/formatters";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";

export class CmcQac extends Component {
    static template = "cmc_base.CmcQac";
    static components = { Layout };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ loading: true, runs: [], runId: false, compareId: false, rows: "nature", columns: "center", data: null });
        this.rowGroups = [["nature", _t("Nature")], ["group", _t("Parent Nature")], ["behavior", _t("Behavior")]];
        this.columnGroups = [
            ["center", _t("Center")], ["root", _t("Center with Sub-centers")], ["typology", _t("Typology")],
            ["responsibility", _t("Responsibility Center")],
        ];
        onWillStart(async () => {
            this.state.runs = await this.orm.call("cmc.closing.run", "cmc_qac_runs", []);
            const wanted = this.props.action?.context?.cmc_run_id;
            this.state.runId = this.state.runs.some((run) => run.id === wanted) ? wanted : this.state.runs[0]?.id || false;
            await this.load();
        });
    }

    get display() {
        return { controlPanel: {} };
    }

    get args() {
        return [this.state.runId, this.state.compareId, this.state.rows, this.state.columns];
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.data = this.state.runId ? await this.orm.call("cmc.closing.run", "cmc_qac_data", this.args) : null;
        } finally {
            this.state.loading = false;
        }
    }

    async onChange(key, ev) {
        const value = ev.target.value;
        this.state[key] = key.endsWith("Id") ? Number(value) || false : value;
        await this.load();
    }

    money(value) {
        return formatMonetary(value, { currencyId: this.state.data.currency_id });
    }

    async openCell(row, column) {
        const { runId, rows, columns } = this.state;
        this.action.doAction(await this.orm.call("cmc.closing.run", "cmc_qac_open_cell", [runId, row.key, column.key, rows, columns]));
    }

    async exportSheet() {
        const file = await this.orm.call("cmc.closing.run", "cmc_qac_export", this.args);
        const link = document.createElement("a");
        link.href = `data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,${file.content}`;
        link.download = file.name;
        link.click();
        browser.setTimeout(() => link.remove());
    }
}

registry.category("actions").add("cmc_qac", CmcQac);
