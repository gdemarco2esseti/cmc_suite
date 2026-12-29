/** @odoo-module **/
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, useState } from "@odoo/owl";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

// Optional payload keys, a table without them renders as before:
// data.drill (record method called with row and column key), data.sticky, data.note,
// row.drill (false = no lines behind), row.format ("number" = not money), row.favourable,
// row.optional (not shown when every figure is zero),
// column.group, column.drill, column.variance_of (key of row.favourable; on percent rows the figure is in p.p.),
// data.total_label (header of the total column).
export class CmcReclassTable extends Component {
    static template = "cmc_base.CmcReclassTable";
    static props = { ...standardFieldProps };

    setup() {
        this.state = useState({ view: 0 });
        this.action = useService("action");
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
    // the total of a comparison and its variance follow the total
    get columns() {
        return this.table.columns.filter((column) => !column.key.startsWith("total:"));
    }
    get totalColumns() {
        return this.table.columns.filter((column) => column.key.startsWith("total:"));
    }
    get rows() {
        return this.table.rows.filter(
            (row) => !row.optional || row.total || Object.values(row.values || {}).some(Boolean)
        );
    }
    get hasTable() {
        const table = this.data && this.table;
        return Boolean(table && table.columns && (table.columns.length || (this.data.drill && table.rows.length)));
    }
    fmt(value, kind, format) {
        if (value === null || value === undefined) {
            return "";
        }
        if (kind === "percent") {
            return value.toFixed(1).replace(".", ",") + "%";
        }
        if (kind === "points") {
            // the dash of the amounts, and never a "-0,0"
            const points = (Math.round(value * 10) / 10 || 0).toFixed(1);
            return points.replace(".", ",").replace("-", "–") + " p.p.";
        }
        const digits = format === "number" && Number.isInteger(value) ? 0 : this.data.digits || 0;
        const s = Math.abs(value).toLocaleString("it-IT", {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits,
            useGrouping: "always",
        });
        const sign = value < 0 ? "–" : "";
        return this.ccy && format !== "number" ? `${sign}${this.ccy} ${s}` : `${sign}${s}`;
    }
    // the difference of two percentages is in percentage points
    cellKind(row, column) {
        return row.kind === "percent" && column.variance_of ? "points" : row.kind;
    }
    canDrill(row, column, value) {
        return Boolean(
            this.data.drill && row.drill !== false && column.drill !== false && value !== null && value !== undefined
        );
    }
    trend(row, column) {
        const key = column.variance_of;
        if (!key || !row.favourable || !(key in row.favourable)) {
            return null;
        }
        if (!(row.values && row.values[column.key])) {
            return null;
        }
        return row.favourable[key] ? "favourable" : "unfavourable";
    }
    async drill(row, columnKey) {
        // the server reads the selectors of the record: they are saved first
        if (!(await this.props.record.save())) {
            return;
        }
        await this.action.doActionButton({
            type: "object",
            name: this.data.drill,
            args: JSON.stringify([row.key, columnKey]),
            resModel: this.props.record.resModel,
            resId: this.props.record.resId,
            context: this.props.record.context,
        });
    }
}

export const cmcReclassTable = {
    component: CmcReclassTable,
    supportedTypes: ["json"],
};
registry.category("fields").add("cmc_reclass", cmcReclassTable);
