// Part of Trustera. See LICENSE file for full copyright and licensing details.

import { Component, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * Trustera score of a partner, as on trustera-insights.com: the value, the reliability category and a gradient bar from green
 * (100, reliable) on the left to red (0) on the right, with a marker at the score. Also shows an alarming legal
 * status, the sanctions, the link to the Trustera page and a button to check the company again.
 *
 * Widget of the integer field trustera_score; reads the other trustera_* fields of the record, which the view must
 * load. Odoo 20 runs Owl 3: props through useProps, reactive state through proxy.
 */
export class TrusteraGauge extends Component {
    static template = "trustera.TrusteraGauge";
    props = useProps({ ...standardFieldProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ checking: false });
    }

    get data() {
        return this.props.record.data;
    }

    /** Category of the score, "Unknown" when nothing could be assessed. */
    get category() {
        return this.data.trustera_category || "Unknown";
    }

    /** True when Trustera gave a score, with or without a category (a low confidence gives none). */
    get assessed() {
        return Boolean(this.data.trustera_scored);
    }

    /** Colour of the gauge: the category, grey when the confidence is too low to state one. */
    get tone() {
        return this.assessed ? this.category : "Unknown";
    }

    get score() {
        return this.data.trustera_score || 0;
    }

    /** Green is on the left: a score of 100 sits at 0 %. */
    get position() {
        return Math.min(100, Math.max(0, 100 - this.score));
    }

    /** The category, or "Limited data" / "Insufficient data" when the score has none. */
    get categoryLabel() {
        return this.data.trustera_reliability_label || "";
    }

    get stateLabel() {
        return this.selectionLabel("trustera_state", this.data.trustera_state);
    }

    get checked() {
        return Boolean(this.data.trustera_last_check);
    }

    get sanctionCount() {
        return this.data.trustera_sanction_count || 0;
    }

    /** The legal status when it puts the trust in question (bankrupt, in liquidation, dissolved...), else "". */
    get statusAlert() {
        return this.data.trustera_status_alert
            ? this.selectionLabel("trustera_company_status", this.data.trustera_company_status)
            : "";
    }

    selectionLabel(fieldName, value) {
        const field = this.props.record.fields[fieldName];
        const option = (field?.selection || []).find(([key]) => key === value);
        return option ? option[1] : value || "";
    }

    async check() {
        if (this.state.checking) {
            return;
        }
        this.state.checking = true;
        try {
            if (!(await this.props.record.save())) {
                return;
            }
            const action = await this.orm.call("res.partner", "action_trustera_check", [[this.props.record.resId]]);
            await this.props.record.load();
            if (action) {
                await this.action.doAction(action);
            }
        } finally {
            this.state.checking = false;
        }
    }
}

registry.category("fields").add("trustera_gauge", {
    component: TrusteraGauge,
    displayName: "Trustera gauge",
    supportedTypes: ["integer"],
    // A score of 0 is a value, not an empty field.
    isEmpty: () => false,
});
