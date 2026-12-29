/** @odoo-module **/
import { registry } from "@web/core/registry";
import { Component, useState } from "@odoo/owl";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export class CmcReclassTable extends Component {
    static template = "cmc_base.CmcReclassTable";
    static props = { ...standardFieldProps };

    setup() {
        this.state = useState({ view: 0 });
    }

    get data() {
        return this.props.record.data[this.props.name] || null;
    }
    // a payload may carry alternative dimensions of the same report in `views`
    get table() {
        const views = this.data.views;
        return views ? views[this.state.view] || views[0] : this.data;
    }
    get ccy() {
        return (this.data && this.data.currency) || "";
    }
    fmt(value, kind) {
        if (value === null || value === undefined) {
            return "";
        }
        if (kind === "percent") {
            return value.toFixed(1).replace(".", ",") + "%";
        }
        const s = Math.abs(value).toLocaleString("it-IT", {
            minimumFractionDigits: this.data.digits || 0,
            maximumFractionDigits: this.data.digits || 0,
            useGrouping: "always",
        });
        const sign = value < 0 ? "–" : "";
        return this.ccy ? `${sign}${this.ccy} ${s}` : `${sign}${s}`;
    }
}

export const cmcReclassTable = {
    component: CmcReclassTable,
    supportedTypes: ["json"],
};
registry.category("fields").add("cmc_reclass", cmcReclassTable);
