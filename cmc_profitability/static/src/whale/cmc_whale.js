import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export class CmcWhaleCurve extends Component {
    static template = "cmc_profitability.CmcWhaleCurve";
    static props = { ...standardFieldProps };

    get data() {
        return this.props.record.data[this.props.name] || { rows: [], legend: [] };
    }
}

registry.category("fields").add("cmc_whale", {
    component: CmcWhaleCurve,
    supportedTypes: ["json"],
});
