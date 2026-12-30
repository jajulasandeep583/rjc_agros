// Gate Entry -> Weighbridge Ticket -> Inward Quality Check -> receipt / bill: form behaviour.
(function () {
	const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
	const call = (method, args) => frappe.call({ method: "rjc_agros.flow." + method, args, freeze: true });

	if (!document.getElementById("rjc-trail-css")) {
		const st = document.createElement("style");
		st.id = "rjc-trail-css";
		st.textContent = `
.rjc-trail{display:flex;flex-wrap:wrap;gap:6px 0;align-items:flex-start;padding:4px 0}
.rjc-step{flex:1 1 120px;min-width:120px;position:relative;text-align:center;font-size:12px;color:var(--text-muted)}
.rjc-step:not(:last-child)::after{content:"";position:absolute;top:13px;left:calc(50% + 16px);right:calc(-50% + 16px);height:2px;background:var(--border-color)}
.rjc-step.done:not(:last-child)::after{background:#16a34a}
.rjc-dot{width:26px;height:26px;line-height:24px;border-radius:50%;border:2px solid var(--border-color);margin:0 auto 4px;background:var(--fg-color);font-weight:600;position:relative;z-index:1}
.rjc-step.done .rjc-dot{background:#16a34a;border-color:#16a34a;color:#fff}
.rjc-step.part .rjc-dot{border-color:#d97706;color:#d97706}
.rjc-step.bad .rjc-dot{background:#dc2626;border-color:#dc2626;color:#fff}
.rjc-step-l{font-weight:600;color:var(--text-color)}
.rjc-step-d{line-height:1.35}`;
		document.head.appendChild(st);
	}

	const trail_html = (d) =>
		`<div class="rjc-trail">${d.steps
			.map((s, i) => {
				const cls = s.bad ? "bad" : s.done ? "done" : s.part ? "part" : "";
				const detail = s.route && s.detail ? `<a href="${esc(s.route)}">${esc(s.detail)}</a>` : esc(s.detail || "");
				return `<div class="rjc-step ${cls}"><div class="rjc-dot">${s.bad ? "\u2715" : s.done ? "\u2713" : i + 1}</div><div class="rjc-step-l">${esc(
					__(s.label)
				)}</div><div class="rjc-step-d">${esc(s.time || "")}${s.time && s.detail ? "<br>" : ""}${detail}</div></div>`;
			})
			.join("")}</div>`;

	const show_trail = (frm, gate_entry) =>
		call("info", { gate_entry }).then((r) => {
			frm.dashboard.clear_headline && frm.dashboard.clear_headline();
			frm.dashboard.set_headline(trail_html(r.message));
			return r.message;
		});

	const open_new = (r) => {
		const doc = r.message;
		frappe.model.sync(doc);
		frappe.set_route("Form", doc.doctype, doc.name);
	};

	// ------------------------------------------------------------------------------------------ Gate Entry
	frappe.ui.form.on("Gate Entry", {
		setup(frm) {
			frm.set_query("purchase_order", () => ({ filters: { supplier: frm.doc.supplier || undefined, docstatus: 1, status: ["not in", ["Closed", "Completed"]] } }));
			frm.set_query("sales_order", () => ({ filters: { customer: frm.doc.customer || undefined, docstatus: 1, status: ["not in", ["Closed", "Completed"]] } }));
			frm.set_query("weighbridge_ticket", () => ({
				query: "rjc_agros.flow.ticket_query",
				filters: { gate_entry: frm.is_new() ? "" : frm.doc.name, vehicle_no: frm.doc.vehicle_no || "" },
			}));
		},
		item_code(frm) {
			if (!frm.doc.item_code || frm.doc.entry_type !== "Inward") return;
			frappe.db.get_value("Item", frm.doc.item_code, "inspection_required_before_purchase").then((r) => {
				if (r.message && cint(r.message.inspection_required_before_purchase)) frm.set_value("qc_required", 1);
			});
		},
		purchase_order(frm) {
			if (!frm.doc.purchase_order) return;
			frappe.db.get_doc("Purchase Order", frm.doc.purchase_order).then((po) => {
				if (!frm.doc.supplier) frm.set_value("supplier", po.supplier);
				const row = po.items.find((r) => flt(r.qty) > flt(r.received_qty)) || po.items[0];
				if (row && !frm.doc.item_code && po.items.length === 1) frm.set_value("item_code", row.item_code);
			});
		},
		sales_order(frm) {
			if (!frm.doc.sales_order) return;
			frappe.db.get_doc("Sales Order", frm.doc.sales_order).then((so) => {
				if (!frm.doc.customer) frm.set_value("customer", so.customer);
				if (so.items.length === 1 && !frm.doc.item_code) frm.set_value("item_code", so.items[0].item_code);
			});
		},
		refresh(frm) {
			if (frm.is_new()) return;
			const name = frm.doc.name;
			show_trail(frm, name).then((d) => {
				const live = !["Gate Out", "Cancelled"].includes(d.status);
				if (live && d.weighment_required && !d.ticket) {
					frm.add_custom_button(__("Find Weighbridge Ticket"), () => call("link_ticket", { gate_entry: name }).then(() => frm.reload_doc()));
				}
				if (d.entry_type === "Inward" && !d.quality_check && d.status !== "Cancelled") {
					const b = frm.add_custom_button(__("Quality Check"), () => frappe.new_doc("Inward Quality Check", { gate_entry: name }));
					if (d.qc_required) b.addClass("btn-primary");
				}
				if (d.can_receive && !d.purchase_receipt && !d.purchase_invoice) {
					frm.add_custom_button(__("Purchase Receipt"), () => call("make_purchase_receipt", { gate_entry: name }).then(open_new), __("Create"));
				}
				if (d.can_receive && !d.purchase_invoice) {
					frm.add_custom_button(__("Purchase Invoice"), () => call("make_purchase_invoice", { gate_entry: name }).then(open_new), __("Create"));
				}
				if (live) {
					frm.add_custom_button(__("Gate Out"), () => call("gate_out", { gate_entry: name }).then(() => frm.reload_doc()));
					frm.page.add_menu_item(__("Cancel this Gate Entry"), () =>
						frappe.confirm(__("Cancel gate entry {0}? Use this only for a wrong entry or a vehicle that was turned back.", [name]), () =>
							call("cancel_gate_entry", { gate_entry: name }).then(() => frm.reload_doc())
						)
					);
				}
			});
		},
	});

	// ------------------------------------------------------------------------------------------ Weighbridge Ticket (sent by the weighbridge software)
	frappe.ui.form.on("Weighbridge Ticket", {
		refresh(frm) {
			if (frm.is_new()) return;
			const ge = frm.doc.rjc_gate_entry;
			if (!ge) {
				const open = (label, dt, n) => n && frm.add_custom_button(__(label), () => frappe.set_route("Form", dt, n), __("Open"));
				open("Purchase Receipt", "Purchase Receipt", frm.doc.rjc_purchase_receipt);
				open("Purchase Invoice", "Purchase Invoice", frm.doc.rjc_purchase_invoice);
				open("Delivery Note", "Delivery Note", frm.doc.rjc_delivery_note);
				open("Sales Invoice", "Sales Invoice", frm.doc.rjc_sales_invoice);
			}
			if (!ge && frm.doc.rjc_quality_check) {
				frm.add_custom_button(__("Inward Quality Check"), () => frappe.set_route("Form", "Inward Quality Check", frm.doc.rjc_quality_check), __("Open"));
			} else if (!ge && frm.doc.status !== "Cancelled" && frm.doc.direction !== "Outward" && frappe.model.can_create("Inward Quality Check")) {
				frm.add_custom_button(__("Quality Check"), () => frappe.new_doc("Inward Quality Check", { weighbridge_ticket: frm.doc.name }));
			}
			if (ge) {
				show_trail(frm, ge);
				const open = (label, dt, n) => n && frm.add_custom_button(__(label), () => frappe.set_route("Form", dt, n), __("Open"));
				open("Gate Entry", "Gate Entry", ge);
				open("Inward Quality Check", "Inward Quality Check", frm.doc.rjc_quality_check);
				open("Purchase Receipt", "Purchase Receipt", frm.doc.rjc_purchase_receipt);
				open("Purchase Invoice", "Purchase Invoice", frm.doc.rjc_purchase_invoice);
				open("Delivery Note", "Delivery Note", frm.doc.rjc_delivery_note);
				open("Sales Invoice", "Sales Invoice", frm.doc.rjc_sales_invoice);
			} else if (frm.doc.status !== "Cancelled" && frappe.model.can_create("Gate Entry")) {
				frm.add_custom_button(__("Make Gate Entry"), () =>
					call("gate_entry_from_ticket", { ticket: frm.doc.name }).then((r) => frappe.new_doc("Gate Entry", r.message))
				);
			}
		},
	});

	// ------------------------------------------------------------------------------------------ Inward Quality Check
	const set_status = (frm) => {
		(frm.doc.readings || []).forEach((r) => {
			if (!cint(r.numeric)) return;
			const lo = flt(r.min_value), hi = flt(r.max_value), v = flt(r.reading);
			r.status = (lo && v < lo) || (hi && v > hi) ? "Rejected" : "Accepted";
		});
		frm.refresh_field("readings");
	};
	const load_tests = (frm, template) => {
		if (!frm.doc.item_code && !template && !frm.doc.gate_entry && !frm.doc.weighbridge_ticket) return;
		frappe.call({ method: "rjc_agros.flow.load_template", args: { item_code: frm.doc.item_code || null, template: template || null, gate_entry: frm.doc.gate_entry || null, ticket: frm.doc.weighbridge_ticket || null } }).then((r) => {
			const d = r.message || {};
			if (!d.template) {
				if (!(frm.doc.readings || []).length)
					frappe.show_alert({ message: __("No test list found for this material. Pick a Template, or add the tests by hand."), indicator: "orange" });
				return;
			}
			const have = frm.doc.readings || [];
			const same = d.template === frm.doc.template && have.length === (d.rows || []).length && have.every((x, i) => x.parameter === d.rows[i].parameter);
			if (same) return;
			frm.doc.template = d.template;
			frm.refresh_field("template");
			frm.clear_table("readings");
			(d.rows || []).forEach((x) => frm.add_child("readings", x));
			set_status(frm);
		});
	};
	// a quality check can start from the weighbridge ticket alone: the ticket gives the gate entry when it has one,
	// otherwise the vehicle, party and item
	const fill_from_ticket = (frm) => {
		const ticket = frm.doc.weighbridge_ticket;
		if (!ticket) {
			// the ticket was taken off: what came from it goes too (a check opened from a gate entry keeps its values)
			if (!frm.doc.gate_entry) frm.set_value({ vehicle_no: null, party_name: null, supplier: null });
			return;
		}
		frappe.call({ method: "rjc_agros.flow.quality_ticket_details", args: { ticket } }).then(async (r) => {
			if (frm.doc.weighbridge_ticket !== ticket) return; // another ticket was chosen meanwhile
			const t = r.message || {};
			if (t.gate_entry) {
				if (frm.doc.gate_entry !== t.gate_entry) await frm.set_value("gate_entry", t.gate_entry);
				// a gate entry without an item: the item still comes from the ticket's material
				if (!frm.doc.item_code && t.item_code) await frm.set_value("item_code", t.item_code);
				return;
			}
			// the ticket has no gate entry: a gate entry left from an earlier choice must not stay behind, hidden
			if (frm.doc.gate_entry) await frm.set_value("gate_entry", null);
			await frm.set_value({ vehicle_no: t.vehicle_no, party_name: t.party_name, supplier: t.supplier });
			if ((frm.doc.item_code || null) !== (t.item_code || null)) await frm.set_value("item_code", t.item_code || null);
			load_tests(frm);
		});
	};
	frappe.ui.form.on("Inward Quality Check", {
		setup(frm) {
			frm.set_query("tested_by", () => ({ query: "rjc_agros.flow.employee_query" }));
			frm.set_query("weighbridge_ticket", () => ({ query: "rjc_agros.flow.quality_ticket_query", filters: { quality_check: frm.is_new() ? "" : frm.doc.name } }));
			frm.set_query("gate_entry", () => ({ filters: { entry_type: "Inward", status: ["!=", "Cancelled"], quality_check: ["is", "not set"] } }));
		},
		onload(frm) {
			if (frm.is_new() && frm.doc.weighbridge_ticket && !frm.doc.gate_entry) fill_from_ticket(frm);
			if (frm.is_new() && !frm.doc.tested_by) {
				// the lab person who is logged in, when their Employee record has this login
				frappe.call({ method: "rjc_agros.flow.quality_defaults" }).then((r) => {
					const d = r.message || {};
					if (d.tested_by && !frm.doc.tested_by) frm.set_value({ tested_by: d.tested_by, tested_by_name: d.tested_by_name });
				});
			}
			if (frm.is_new() && frm.doc.gate_entry && !(frm.doc.readings || []).length) {
				frappe.db.get_value("Gate Entry", frm.doc.gate_entry, ["item_code", "weighbridge_ticket"]).then((r) => {
					const g = r.message || {};
					if (g.item_code && !frm.doc.item_code) frm.doc.item_code = g.item_code;
					frm.doc.weighbridge_ticket = g.weighbridge_ticket;
					frm.refresh_fields();
					load_tests(frm);
				});
			}
		},
		gate_entry(frm) {
			if (!frm.doc.gate_entry) return;
			frappe.db.get_value("Gate Entry", frm.doc.gate_entry, ["item_code", "weighbridge_ticket"]).then((r) => {
				const g = r.message || {};
				frm.set_value("weighbridge_ticket", g.weighbridge_ticket);
				if (g.item_code) frm.set_value("item_code", g.item_code).then(() => load_tests(frm));
				else load_tests(frm);
			});
		},
		weighbridge_ticket(frm) {
			fill_from_ticket(frm);
		},
		tested_by(frm) {
			// the name is shown also to lab staff who cannot open the HR record
			if (!frm.doc.tested_by) return frm.set_value("tested_by_name", null);
			frappe.call({ method: "rjc_agros.flow.employee_name", args: { employee: frm.doc.tested_by } }).then((r) => frm.set_value("tested_by_name", r.message || null));
		},
		item_code(frm) {
			if (!(frm.doc.readings || []).some((r) => r.parameter)) load_tests(frm);
		},
		template(frm) {
			if (frm.doc.template) load_tests(frm, frm.doc.template);
		},
		refresh(frm) {
			if (frm.is_new()) return;
			const open = (label, dt, n) => n && frm.add_custom_button(__(label), () => frappe.set_route("Form", dt, n), __("Open"));
			if (!frm.doc.gate_entry) {
				open("Weighbridge Ticket", "Weighbridge Ticket", frm.doc.weighbridge_ticket);
				return;
			}
			show_trail(frm, frm.doc.gate_entry);
			open("Gate Entry", "Gate Entry", frm.doc.gate_entry);
			open("Weighbridge Ticket", "Weighbridge Ticket", frm.doc.weighbridge_ticket);
			frappe.db.get_value("Gate Entry", frm.doc.gate_entry, ["purchase_order", "purchase_receipt", "purchase_invoice"]).then((r) => {
				const g = r.message || {};
				open("Purchase Order", "Purchase Order", g.purchase_order);
				open("Purchase Receipt", "Purchase Receipt", g.purchase_receipt);
				open("Purchase Invoice", "Purchase Invoice", g.purchase_invoice);
			});
		},
	});
	frappe.ui.form.on("Inward Quality Reading", { reading: set_status, min_value: set_status, max_value: set_status });

	// ------------------------------------------------------------------------------------------ receipts, bills, delivery notes, invoices
	const FIELDS = ["rjc_weighbridge_ticket", "rjc_vehicle_no", "rjc_gross_weight", "rjc_tare_weight", "rjc_net_weight", "rjc_quality_check", "rjc_quality_result", "rjc_deduction_pct"];
	const NUMBERS = ["rjc_gross_weight", "rjc_tare_weight", "rjc_net_weight", "rjc_deduction_pct"];
	// put the values on the form without the gate entry and ticket fields answering each other
	const fill = (frm, d, fields) => {
		const vals = {};
		fields.forEach((f) => {
			if (frm.fields_dict[f]) vals[f] = d[f] == null ? (NUMBERS.includes(f) ? 0 : null) : d[f];
		});
		frm.__rjc_fill = (frm.__rjc_fill || 0) + 1;
		return Promise.resolve(frm.set_value(vals)).finally(() => frm.__rjc_fill--);
	};
	["Purchase Receipt", "Purchase Invoice", "Delivery Note", "Sales Invoice"].forEach((dt) => {
		const inward = dt.startsWith("Purchase");
		const after_fill = (frm, d) => {
			if (dt === "Purchase Invoice") {
				if (d.challan_no && !frm.doc.bill_no) frm.set_value("bill_no", d.challan_no);
				if (d.challan_date && !frm.doc.bill_date) frm.set_value("bill_date", d.challan_date);
			}
			if (d.rjc_quality_result === "Rejected") frappe.msgprint(__("This load was rejected by the lab."));
		};
		frappe.ui.form.on(dt, {
			setup(frm) {
				if (!frm.fields_dict.rjc_gate_entry) return;
				frm.set_query("rjc_gate_entry", () => ({
					query: "rjc_agros.flow.gate_entry_query",
					filters: { doctype: dt, party: (inward ? frm.doc.supplier : frm.doc.customer) || "" },
				}));
				if (frm.fields_dict.rjc_weighbridge_ticket)
					frm.set_query("rjc_weighbridge_ticket", () => ({
						query: "rjc_agros.flow.document_ticket_query",
						filters: { doctype: dt, name: frm.is_new() ? "" : frm.doc.name },
					}));
			},
			// the gate entry is chosen: its ticket, weights and quality result follow
			rjc_gate_entry(frm) {
				if (frm.__rjc_fill) return;
				if (!frm.doc.rjc_gate_entry) return fill(frm, {}, FIELDS);
				call("gate_details", { gate_entry: frm.doc.rjc_gate_entry }).then((r) => {
					const d = r.message || {};
					fill(frm, d, FIELDS).then(() => after_fill(frm, d));
				});
			},
			// the weighbridge ticket number is entered: vehicle and weights follow, and the gate entry if the ticket has one
			rjc_weighbridge_ticket(frm) {
				if (frm.__rjc_fill) return;
				const ticket = frm.doc.rjc_weighbridge_ticket;
				const rest = ["rjc_gate_entry"].concat(FIELDS.slice(1));
				if (!ticket) return fill(frm, {}, rest);
				call("ticket_details", { ticket, doctype: dt }).then((r) => {
					if (frm.doc.rjc_weighbridge_ticket !== ticket) return; // another ticket was entered meanwhile
					const d = r.message || {};
					fill(frm, d, rest).then(() => after_fill(frm, d));
					if (!d.rjc_gate_entry && d.status && d.status !== "Completed")
						frappe.show_alert({ message: __("Weighbridge Ticket {0} is not complete yet (second weight pending).", [ticket]), indicator: "orange" });
				});
			},
			refresh(frm) {
				if (frm.is_new() || !(frm.doc.rjc_gate_entry || frm.doc.rjc_weighbridge_ticket)) return;
				if (frm.doc.rjc_gate_entry) show_trail(frm, frm.doc.rjc_gate_entry);
				const open = (label, d, n) => n && frm.add_custom_button(__(label), () => frappe.set_route("Form", d, n), __("Weighbridge"));
				open("Weighbridge Ticket", "Weighbridge Ticket", frm.doc.rjc_weighbridge_ticket);
				open("Gate Entry", "Gate Entry", frm.doc.rjc_gate_entry);
				open("Inward Quality Check", "Inward Quality Check", frm.doc.rjc_quality_check);
			},
		});
	});

	// a purchase order shows the vehicles that came against it
	frappe.ui.form.on("Purchase Order", {
		refresh(frm) {
			if (frm.doc.docstatus !== 1 || !frappe.model.can_read("Gate Entry")) return;
			frm.add_custom_button(__("Gate Entries"), () => frappe.set_route("List", "Gate Entry", { purchase_order: frm.doc.name }), __("View"));
		},
	});
})();

// Quality Check tile on the desk home screen, next to the Weighbridge tile (the framework shows one tile per app).
(function () {
	const TILE = { label: "Quality Check", logo_url: "/assets/rjc_agros/images/quality-check.svg?v=1" };
	const ROUTE = "/desk/quality-check/inward-quality-check";
	function add_tile(desktop) {
		const $grid = desktop.wrapper && desktop.wrapper.find(".icons-container > .icons").first();
		if (!$grid || !$grid.length || $grid.attr("data-rjc-tiles")) return;
		if (!frappe.model.can_read("Inward Quality Check")) return;
		$grid.attr("data-rjc-tiles", 1);
		const $before = $grid.children();
		desktop.add_icon($grid, TILE, ROUTE);
		const $ours = $grid.children().not($before);
		const $wb = $before.filter(function () {
			return $(this).find("img[src*='gate-weighbridge']").length > 0;
		});
		if ($wb.length) $wb.last().after($ours);
	}
	$(document).on("desktop_screen", function (e, data) {
		try {
			if (data && data.desktop) add_tile(data.desktop);
		} catch (err) {
			console.warn("RJC quality tile", err);
		}
	});
})();
