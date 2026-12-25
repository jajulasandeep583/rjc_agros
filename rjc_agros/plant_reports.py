"""Script reports of the gate flow. Each report file calls run(<report name>, filters)."""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, today


def col(label, fieldname, fieldtype="Data", width=110, options=None, precision=None):
	c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
	if options:
		c["options"] = options
	if precision is not None:
		c["precision"] = precision
	return c


def _range(f):
	return getdate(f.get("from_date") or add_days(today(), -30)), getdate(f.get("to_date") or today())


def run(name, filters):
	return REPORTS[name](frappe._dict(filters))


def gate_entry_register(f):
	"""Every vehicle that came in or went out: weights, quality, receipt and bill."""
	d1, d2 = _range(f)
	cond, vals = "", {"d1": d1, "d2": d2}
	for k in ("entry_type", "material_category", "status", "supplier"):
		if f.get(k):
			cond += " and g.%s = %%(%s)s" % (k, k)
			vals[k] = f[k]
	rows = frappe.db.sql(
		"""select g.name, g.gate_in, g.gate_out, g.entry_type, g.material_category, g.vehicle_no, g.party_name,
			coalesce(nullif(g.item_name, ''), g.material_description) as material, g.challan_no, g.challan_qty, g.weighbridge_ticket,
			g.gross_weight, g.tare_weight, g.net_weight_mt, g.quality_check, g.quality_result, g.deduction_pct, g.accepted_qty_mt,
			g.purchase_order, g.purchase_receipt, g.purchase_invoice, g.delivery_note, g.sales_invoice, g.status, g.turnaround_minutes,
			g.driver_name, g.driver_mobile, g.gate_pass_no
		from `tabGate Entry` g where date(g.gate_in) between %(d1)s and %(d2)s {0} order by g.gate_in desc""".format(cond), vals, as_dict=True)
	for r in rows:
		r.difference_mt = flt(flt(r.net_weight_mt) - flt(r.challan_qty), 3) if flt(r.challan_qty) and flt(r.net_weight_mt) else None
	cols = [col("Gate Entry", "name", "Link", 120, "Gate Entry"), col("Gate In", "gate_in", "Datetime", 150), col("Gate Out", "gate_out", "Datetime", 150),
		col("Movement", "entry_type", width=90), col("Category", "material_category", width=120), col("Vehicle No", "vehicle_no", width=115),
		col("Party", "party_name", width=220), col("Material", "material", width=180), col("Challan No", "challan_no", width=110),
		col("Challan (MT)", "challan_qty", "Float", 105, precision=3), col("Weighbridge Ticket", "weighbridge_ticket", "Link", 130, "Weighbridge Ticket"),
		col("Gross (kg)", "gross_weight", "Float", 100, precision=0), col("Tare (kg)", "tare_weight", "Float", 95, precision=0),
		col("Net (MT)", "net_weight_mt", "Float", 95, precision=3), col("Difference from Challan (MT)", "difference_mt", "Float", 130, precision=3),
		col("Quality Check", "quality_check", "Link", 125, "Inward Quality Check"), col("Quality Result", "quality_result", width=160),
		col("Deduction %", "deduction_pct", "Float", 100, precision=2), col("Accepted (MT)", "accepted_qty_mt", "Float", 110, precision=3),
		col("Purchase Order", "purchase_order", "Link", 140, "Purchase Order"), col("Purchase Receipt", "purchase_receipt", "Link", 135, "Purchase Receipt"),
		col("Purchase Invoice", "purchase_invoice", "Link", 135, "Purchase Invoice"), col("Delivery Note", "delivery_note", "Link", 125, "Delivery Note"),
		col("Sales Invoice", "sales_invoice", "Link", 125, "Sales Invoice"), col("Status", "status", width=100),
		col("Time in Plant (min)", "turnaround_minutes", "Int", 130), col("Driver", "driver_name", width=110), col("Driver Mobile", "driver_mobile", width=110),
		col("Gate Pass No", "gate_pass_no", width=110)]
	live = [r for r in rows if r.status != "Cancelled"]
	inside = len([r for r in live if r.status != "Gate Out"])
	done = [r.turnaround_minutes for r in live if r.status == "Gate Out" and r.turnaround_minutes]
	summary = [
		{"label": _("Vehicles In"), "value": len([r for r in live if r.entry_type == "Inward"]), "datatype": "Int"},
		{"label": _("Vehicles Out"), "value": len([r for r in live if r.entry_type == "Outward"]), "datatype": "Int"},
		{"label": _("Inward (MT)"), "value": flt(sum(flt(r.net_weight_mt) for r in live if r.entry_type == "Inward"), 3), "datatype": "Float"},
		{"label": _("Outward (MT)"), "value": flt(sum(flt(r.net_weight_mt) for r in live if r.entry_type == "Outward"), 3), "datatype": "Float"},
		{"label": _("Still Inside"), "value": inside, "datatype": "Int", "indicator": "Orange" if inside else "Green"},
		{"label": _("Average Time in Plant (min)"), "value": round(sum(done) / len(done)) if done else 0, "datatype": "Int"},
	]
	return cols, rows, None, None, summary


def inward_quality_register(f):
	"""One row per test reading, so every load shows what was tested and why it was accepted or rejected."""
	d1, d2 = _range(f)
	cond, vals = "", {"d1": d1, "d2": d2}
	for k in ("supplier", "item_code", "result"):
		if f.get(k):
			cond += " and q.%s = %%(%s)s" % (k, k)
			vals[k] = f[k]
	rows = frappe.db.sql(
		"""select q.name, q.sample_time, q.gate_entry, q.vehicle_no, q.party_name, q.item_name, q.weighbridge_ticket, g.net_weight_mt,
			q.result, q.deduction_pct, g.accepted_qty_mt, r.parameter, r.acceptance, r.min_value, r.max_value, r.numeric, r.reading, r.observation,
			r.status as reading_status, q.tested_by, q.remarks, g.purchase_receipt, g.purchase_invoice
		from `tabInward Quality Check` q join `tabGate Entry` g on g.name = q.gate_entry
		left join `tabInward Quality Reading` r on r.parent = q.name and r.parenttype = 'Inward Quality Check'
		where date(q.sample_time) between %(d1)s and %(d2)s {0} order by q.sample_time desc, q.name, r.idx""".format(cond), vals, as_dict=True)
	checks = {}
	last = None
	for r in rows:
		checks[r.name] = r.result
		r.value = (flt(r.reading) if r.numeric else None)
		if r.name == last:
			# the load's own details are shown once, on its first reading
			for k in ("sample_time", "gate_entry", "vehicle_no", "party_name", "item_name", "weighbridge_ticket", "net_weight_mt", "result", "deduction_pct",
				"accepted_qty_mt", "tested_by", "remarks", "purchase_receipt", "purchase_invoice"):
				r[k] = None
		last = r.name
	cols = [col("Quality Check", "name", "Link", 125, "Inward Quality Check"), col("Sample Time", "sample_time", "Datetime", 150),
		col("Gate Entry", "gate_entry", "Link", 120, "Gate Entry"), col("Vehicle No", "vehicle_no", width=115), col("Supplier", "party_name", width=210),
		col("Item", "item_name", width=180), col("Test", "parameter", width=160), col("Acceptance Criteria", "acceptance", width=140),
		col("Minimum", "min_value", "Float", 85, precision=2), col("Maximum", "max_value", "Float", 85, precision=2),
		col("Reading", "value", "Float", 85, precision=2), col("Observation", "observation", width=130), col("Test Status", "reading_status", width=100),
		col("Result", "result", width=170), col("Deduction %", "deduction_pct", "Float", 100, precision=2),
		col("Weighbridge Ticket", "weighbridge_ticket", "Link", 130, "Weighbridge Ticket"), col("Net (MT)", "net_weight_mt", "Float", 95, precision=3),
		col("Accepted (MT)", "accepted_qty_mt", "Float", 110, precision=3), col("Tested By", "tested_by", width=110),
		col("Purchase Receipt", "purchase_receipt", "Link", 135, "Purchase Receipt"), col("Purchase Invoice", "purchase_invoice", "Link", 135, "Purchase Invoice"),
		col("Remarks", "remarks", width=200)]
	n = len(checks)
	rej = len([v for v in checks.values() if v == "Rejected"])
	summary = [
		{"label": _("Loads Tested"), "value": n, "datatype": "Int"},
		{"label": _("Accepted"), "value": len([v for v in checks.values() if v == "Accepted"]), "datatype": "Int", "indicator": "Green"},
		{"label": _("Accepted with Deduction or Deviation"), "value": len([v for v in checks.values() if v and v.startswith("Accepted with")]), "datatype": "Int",
			"indicator": "Orange"},
		{"label": _("Rejected"), "value": rej, "datatype": "Int", "indicator": "Red" if rej else "Green"},
	]
	return cols, rows, None, None, summary


def weighbridge_ticket_tracking(f):
	"""Every weighbridge ticket with the gate entry, quality check and bill it is tied to, so nothing weighed stays unbilled."""
	if not frappe.db.exists("DocType", "Weighbridge Ticket"):
		return [col("Note", "note", width=400)], [{"note": _("This site has no Weighbridge Ticket records.")}]
	d1, d2 = _range(f)
	having = {"No Gate Entry": " and g.name is null", "No Quality Check": " and g.name is not null and g.entry_type = 'Inward' and ifnull(g.quality_check, '') = ''",
		"Not Billed": " and t.status = 'Completed' and coalesce(nullif(g.purchase_invoice, ''), nullif(g.sales_invoice, '')) is null"}.get(f.get("pending") or "", "")
	vals = {"d1": d1, "d2": d2}
	if f.get("direction"):
		having += " and t.direction = %(direction)s"
		vals["direction"] = f.direction
	if f.get("ticket_status"):
		having += " and t.status = %(ticket_status)s"
		vals["ticket_status"] = f.ticket_status
	for key, column in (("vehicle_no", "t.vehicle_no"), ("party", "concat(ifnull(t.supplier_name, ''), ' ', ifnull(g.party_name, ''))"),
		("material", "concat(ifnull(t.material_name, ''), ' ', ifnull(g.item_name, ''))")):
		if f.get(key):
			having += " and %s like %%(%s)s" % (column, key)
			vals[key] = "%" + f[key].strip() + "%"
	rows = frappe.db.sql(
		"""select t.name, t.ticket_date, t.status as ticket_status, t.direction, t.vehicle_no, t.supplier_name, t.material_name,
			t.first_weight_at, t.second_weight_at, t.shift_name, t.operator,
			t.gross_weight, t.tare_weight, t.net_weight, round(t.net_weight / 1000, 3) as net_mt, t.needs_review,
			g.name as gate_entry, g.status as gate_status, g.party_name, g.quality_check, g.quality_result, g.accepted_qty_mt,
			g.purchase_order, g.purchase_receipt, g.purchase_invoice, g.delivery_note, g.sales_invoice
		from `tabWeighbridge Ticket` t left join `tabGate Entry` g on g.weighbridge_ticket = t.name
		where date(t.ticket_date) between %(d1)s and %(d2)s and t.status != 'Cancelled' {0} order by t.ticket_date desc""".format(having),
		vals, as_dict=True)
	cols = [col("Ticket", "name", "Link", 90, "Weighbridge Ticket"), col("Ticket Date", "ticket_date", "Datetime", 150), col("Ticket Status", "ticket_status", width=105),
		col("First Weight At", "first_weight_at", "Datetime", 150), col("Second Weight At", "second_weight_at", "Datetime", 150),
		col("Direction", "direction", width=90), col("Vehicle No", "vehicle_no", width=115), col("Party (weighbridge)", "supplier_name", width=220),
		col("Material (weighbridge)", "material_name", width=180), col("Gross (kg)", "gross_weight", "Float", 100, precision=0),
		col("Tare (kg)", "tare_weight", "Float", 95, precision=0), col("Net (kg)", "net_weight", "Float", 95, precision=0),
		col("Net (MT)", "net_mt", "Float", 90, precision=3), col("Needs Review", "needs_review", "Check", 105),
		col("Gate Entry", "gate_entry", "Link", 120, "Gate Entry"), col("Gate Status", "gate_status", width=100), col("Party (ERP)", "party_name", width=210),
		col("Quality Check", "quality_check", "Link", 125, "Inward Quality Check"), col("Quality Result", "quality_result", width=160),
		col("Accepted (MT)", "accepted_qty_mt", "Float", 110, precision=3), col("Purchase Order", "purchase_order", "Link", 140, "Purchase Order"),
		col("Purchase Receipt", "purchase_receipt", "Link", 135, "Purchase Receipt"), col("Purchase Invoice", "purchase_invoice", "Link", 135, "Purchase Invoice"),
		col("Delivery Note", "delivery_note", "Link", 125, "Delivery Note"), col("Sales Invoice", "sales_invoice", "Link", 125, "Sales Invoice"),
		col("Shift", "shift_name", width=90), col("Operator", "operator", width=100)]
	inward_mt = flt(sum(flt(r.net_mt) for r in rows if r.ticket_status == "Completed" and r.direction == "Inward"), 3)
	outward_mt = flt(sum(flt(r.net_mt) for r in rows if r.ticket_status == "Completed" and r.direction == "Outward"), 3)
	no_ge = len([r for r in rows if not r.gate_entry])
	unbilled = len([r for r in rows if r.ticket_status == "Completed" and not (r.purchase_invoice or r.sales_invoice)])
	summary = [
		{"label": _("Tickets"), "value": len(rows), "datatype": "Int"},
		{"label": _("Inward (MT)"), "value": inward_mt, "datatype": "Float"},
		{"label": _("Outward (MT)"), "value": outward_mt, "datatype": "Float"},
		{"label": _("Without Gate Entry"), "value": no_ge, "datatype": "Int", "indicator": "Orange" if no_ge else "Green"},
		{"label": _("Completed but Not Billed"), "value": unbilled, "datatype": "Int", "indicator": "Red" if unbilled else "Green"},
	]
	return cols, rows, None, None, summary


REPORTS = {
	"Gate Entry Register": gate_entry_register,
	"Inward Quality Register": inward_quality_register,
	"Weighbridge Register": weighbridge_ticket_tracking,
}
