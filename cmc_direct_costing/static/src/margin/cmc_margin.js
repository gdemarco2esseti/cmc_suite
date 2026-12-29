/** @odoo-module **/
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { formatFloat } from "@web/views/fields/formatters";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { Component } from "@odoo/owl";

class CmcMarginField extends Component {
    static props = { ...standardFieldProps };

    get data() {
        return this.props.record.data[this.props.name] || null;
    }
    money(value) {
        return formatFloat(value, { digits: [16, 2] });
    }
    volume(value) {
        return formatFloat(value, { digits: [16, 2], trailingZeros: false });
    }
    percent(value) {
        return `${formatFloat(value, { digits: [16, 1] })}%`;
    }
}

export class CmcMarginRanking extends CmcMarginField {
    static template = "cmc_direct_costing.CmcMarginRanking";
}

export class CmcMarginMatrix extends CmcMarginField {
    static template = "cmc_direct_costing.CmcMarginMatrix";

    // two rows: high margin % on top, high volume on the right
    get quadrants() {
        return [
            { key: "push", label: _t("To push"), hint: _t("Low volume, high margin %") },
            { key: "star", label: _t("Star"), hint: _t("High volume, high margin %") },
            { key: "review", label: _t("To review"), hint: _t("Low volume, low margin %") },
            { key: "reprice", label: _t("To reprice"), hint: _t("High volume, low margin %") },
        ].map((quadrant) => ({ ...quadrant, rows: this.data.rows.filter((row) => row.quadrant === quadrant.key) }));
    }
}

for (const [name, component] of [
    ["cmc_margin_ranking", CmcMarginRanking],
    ["cmc_margin_matrix", CmcMarginMatrix],
]) {
    registry.category("fields").add(name, { component, supportedTypes: ["json"] });
}
