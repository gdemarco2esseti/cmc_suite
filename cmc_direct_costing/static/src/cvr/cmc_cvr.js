import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { FloatField, floatField } from "@web/views/fields/float/float_field";
import { formatFloat, formatMonetary } from "@web/views/fields/formatters";
import { MonetaryField, monetaryField } from "@web/views/fields/monetary/monetary_field";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

const SOURCE_DEPENDENCY = [{ name: "source_json", type: "json" }];

/** A parameter with the value read from the source under it, when the two differ. */
function sourced(base, baseField) {
    class CmcSourced extends Component {
        static template = "cmc_direct_costing.CmcSourced";
        static components = { Input: base };
        static props = base.props;

        get read() {
            const read = this.props.record.data.source_json?.[this.props.name];
            const value = this.props.record.data[this.props.name];
            if (!read || Math.abs(read.value - value) < 0.000001) {
                return null;
            }
            return { value: formatFloat(read.value, { digits: [16, 2] }), source: read.source };
        }
    }
    return { ...baseField, component: CmcSourced, fieldDependencies: SOURCE_DEPENDENCY };
}

registry.category("fields").add("cmc_sourced_float", sourced(FloatField, floatField));
registry.category("fields").add("cmc_sourced_monetary", sourced(MonetaryField, monetaryField));

class CmcCvrBase extends Component {
    static props = { ...standardFieldProps };

    get data() {
        return this.props.record.data[this.props.name];
    }
    money(value) {
        return formatMonetary(value, { currencyId: this.props.record.data.currency_id?.id });
    }
    number(value, digits = 0) {
        return formatFloat(value, { digits: [16, digits] });
    }
    percent(value) {
        return value === null ? _t("n.a.") : `${value > 0 ? "+" : ""}${this.number(value, 1)}%`;
    }
}

const WIDTH = 560;
const HEIGHT = 300;
const PAD = { left: 90, right: 20, top: 34, bottom: 34 };

/** A plot of `series` over x; every value is also written in a table under it. */
function plot(series, xMax, band, markers, format) {
    const ys = series.flatMap((serie) => serie.points.map((point) => point[1])).concat(0);
    const yMin = Math.min(...ys);
    const yMax = Math.max(...ys);
    const x = (value) => PAD.left + (value / (xMax || 1)) * (WIDTH - PAD.left - PAD.right);
    const y = (value) =>
        HEIGHT - PAD.bottom - ((value - yMin) / (yMax - yMin || 1)) * (HEIGHT - PAD.top - PAD.bottom);
    return {
        lines: series.map((serie) => ({
            ...serie,
            path: serie.points.map((point) => `${x(point[0])},${y(point[1])}`).join(" "),
            dots: serie.points.map((point) => ({ x: x(point[0]), y: y(point[1]) })),
        })),
        zero: y(0),
        yTicks: [...new Set([yMin, 0, yMax])].map((value) => ({ y: y(value), label: format(value) })),
        band: band && {
            x: x(band.min || 0),
            width: x(Math.min(band.max || xMax, xMax)) - x(band.min || 0),
            label: band.label,
        },
        // the larger volume is labelled to the right of its line, the other to the left: they do not cross
        markers: markers.map((marker, index) => ({
            ...marker,
            x: x(marker.at),
            y: PAD.top - 20 + index * 13,
            anchor: x(marker.at) < WIDTH - 140 && markers.every((other) => other.at <= marker.at) ? "start" : "end",
        })),
    };
}

export class CmcCvrChart extends CmcCvrBase {
    static template = "cmc_direct_costing.CmcCvrChart";

    get box() {
        return { width: WIDTH, height: HEIGHT, left: PAD.left, right: WIDTH - PAD.right, top: PAD.top, bottom: HEIGHT - PAD.bottom };
    }

    get empty() {
        return this.data.total_cost.every((point, index) => !point.value && !this.data.revenue[index].value);
    }

    get charts() {
        const data = this.data;
        const end = Math.max(...data.result.map((point) => point.volume));
        const points = (name) => data[name].map((point) => [point.volume, point.value]);
        const range = data.range && {
            ...data.range,
            label: _t("Relevant range %(low)s - %(high)s", {
                low: this.number(data.range.min),
                high: this.number(data.range.max),
            }),
        };
        const markers = [];
        if (data.break_even) {
            markers.push({
                key: "bep",
                at: data.break_even.volume,
                dash: "3 3",
                label: _t("Break-even %s", this.number(Math.ceil(data.break_even.volume - 0.000001))),
            });
        }
        if (data.volume) {
            markers.push({ key: "plan", at: data.volume, dash: "10 4", label: _t("Planned volume %s", this.number(data.volume)) });
        }
        const money = (value) => formatMonetary(value, { currencyId: this.props.record.data.currency_id?.id, digits: [16, 0] });
        return [
            {
                key: "revenue",
                title: _t("Profit chart: revenue and total cost"),
                ...plot(
                    [
                        { key: "revenue", label: _t("Revenue (solid line)"), dash: "", css: "text-primary", points: points("revenue") },
                        { key: "cost", label: _t("Total cost (dashed line)"), dash: "8 5", css: "text-danger", points: points("total_cost") },
                    ],
                    end, range, markers, money
                ),
            },
            {
                key: "result",
                title: _t("Profit-volume: operating result"),
                ...plot(
                    [{ key: "result", label: _t("Operating result"), dash: "", css: "text-success", points: points("result") }],
                    end, range, markers, money
                ),
            },
        ];
    }

    get rows() {
        return this.data.result.map((point, index) => ({
            volume: this.number(point.volume, Number.isInteger(point.volume) ? 0 : 2),
            revenue: this.money(this.data.revenue[index].value),
            cost: this.money(this.data.total_cost[index].value),
            result: this.money(point.value),
        }));
    }

    /** Multi-product: the path of the result as the products are added by decreasing P/V. */
    get path() {
        const points = this.data.points;
        const end = Math.max(...points.map((point) => point.revenue));
        return plot(
            [{ key: "path", label: _t("Cumulated result"), dash: "", css: "text-success", points: points.map((p) => [p.revenue, p.result]) }],
            end, null, [], (value) => formatMonetary(value, { currencyId: this.props.record.data.currency_id?.id, digits: [16, 0] })
        );
    }
}

export class CmcCvrLeverage extends CmcCvrBase {
    static template = "cmc_direct_costing.CmcCvrLeverage";

    leverage(row) {
        if (row.status === "undefined") {
            return _t("not defined");
        }
        const value = this.number(row.leverage, 2);
        return row.status === "below_breakeven" ? _t("%s (below break-even)", value) : value;
    }
}

export class CmcCvrTornado extends CmcCvrBase {
    static template = "cmc_direct_costing.CmcCvrTornado";

    get rows() {
        const { base_result: base, rows } = this.data;
        const scale = Math.max(...rows.flatMap((row) => [Math.abs(row.result_up - base), Math.abs(row.result_down - base)])) || 1;
        const bar = (result) => ({ gain: result > base, width: (Math.abs(result - base) / scale) * 100 });
        return rows.map((row) => ({ ...row, bars: [{ key: "up", ...bar(row.result_up) }, { key: "down", ...bar(row.result_down) }] }));
    }

    breakValue(row) {
        if (row.break_value === null) {
            return _t("none");
        }
        const value = row.lever === "fixed_cost" ? this.money(row.break_value) : this.number(row.break_value, row.lever === "volume" ? 0 : 2);
        return row.break_pct === null ? value : `${value} (${this.percent(row.break_pct)})`;
    }
}

export class CmcCvrComparison extends CmcCvrBase {
    static template = "cmc_direct_costing.CmcCvrComparison";

    format(row, column) {
        const value = row.values[column.key];
        if (value === null) {
            return _t("n.a.");
        }
        if (["fixed_cost", "operating_result"].includes(row.key)) {
            return this.money(value);
        }
        if (["volume", "bep_qty"].includes(row.key)) {
            return this.number(Math.ceil(value - 0.000001));
        }
        const text = this.number(value, 2);
        return row.key === "mos_ratio" ? `${text}%` : text;
    }
}

export class CmcCvrAssumptions extends CmcCvrBase {
    static template = "cmc_direct_costing.CmcCvrAssumptions";
}

for (const [name, component] of [
    ["cmc_cvr_chart", CmcCvrChart],
    ["cmc_cvr_leverage", CmcCvrLeverage],
    ["cmc_cvr_tornado", CmcCvrTornado],
    ["cmc_cvr_comparison", CmcCvrComparison],
    ["cmc_cvr_assumptions", CmcCvrAssumptions],
]) {
    registry.category("fields").add(name, { component, supportedTypes: ["json"] });
}
