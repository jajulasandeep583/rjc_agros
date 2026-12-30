"""Vehicle flow at the plant gate.

Gate Entry (security) -> Weighbridge Ticket (comes by itself from the weighbridge software) -> Inward Quality Check (lab)
-> Purchase Receipt / Purchase Invoice (inward) or Delivery Note / Sales Invoice (outward) -> gate out.

The Weighbridge Ticket is not made here: the weighbridge software sends it. This module only ties a ticket to its gate
entry (by vehicle number, or chosen by hand) and never changes what the weighbridge sent. Every step writes its result
back to the Gate Entry, and every receipt or bill carries the gate entry, ticket and quality check it came from.
"""

import re

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime, time_diff_in_seconds

TICKET = "Weighbridge Ticket"
INSIDE = ["At Gate", "Weighing", "Weighed"]
INWARD_DOCS = ("Purchase Receipt", "Purchase Invoice")
OUTWARD_DOCS = ("Delivery Note", "Sales Invoice")
LINK_FIELD = {
	"Purchase Receipt": "purchase_receipt",
	"Purchase Invoice": "purchase_invoice",
	"Delivery Note": "delivery_note",
	"Sales Invoice": "sales_invoice",
}
TICKET_DOC_FIELD = {"rjc_" + f: dt for dt, f in LINK_FIELD.items()}  # field on the ticket -> receipt / bill it shows
MATCH_HOURS = 12  # a ticket belongs to a gate entry of the same vehicle made at most this long before or after


def default_company():
	return frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")


def clean_vehicle_no(v):
	return re.sub(r"[^A-Z0-9]", "", (v or "").upper())


def has_tickets():
	return bool(frappe.db.exists("DocType", TICKET))


# ---------------------------------------------------------------------------------------------- gate entry
def gate_entry_validate(doc):
	if not doc.company:
		doc.company = default_company()
	doc.vehicle_no = clean_vehicle_no(doc.vehicle_no)
	if not doc.vehicle_no:
		frappe.throw(_("Enter the Vehicle No"))
	if doc.entry_type == "Inward":
		doc.customer = None
		doc.sales_order = None
		if doc.supplier:
			doc.party_name = frappe.db.get_value("Supplier", doc.supplier, "supplier_name")
	else:
		doc.purchase_order = None
		doc.qc_required = 0
		if doc.customer:
			doc.supplier = None
			doc.party_name = frappe.db.get_value("Customer", doc.customer, "customer_name")
		elif doc.supplier:
			doc.party_name = frappe.db.get_value("Supplier", doc.supplier, "supplier_name")
	if not doc.party_name:
		frappe.throw(_("Choose the Supplier or Customer, or type the Party Name"))
	if doc.qc_required and not doc.item_code:
		frappe.throw(_("A quality check needs the Item"))
	if not doc.status:
		doc.status = "At Gate"
	if doc.is_new():
		inside = frappe.db.get_value("Gate Entry", {"vehicle_no": doc.vehicle_no, "status": ["in", INSIDE]})
		if inside:
			frappe.throw(_("Vehicle {0} is already inside the plant on {1}").format(doc.vehicle_no, inside))
	if doc.weighbridge_ticket:
		other = frappe.db.get_value("Gate Entry", {"weighbridge_ticket": doc.weighbridge_ticket, "name": ["!=", doc.name or ""]})
		if other:
			frappe.throw(_("Weighbridge Ticket {0} is already on Gate Entry {1}").format(doc.weighbridge_ticket, other))
		if not doc.is_new() and doc.has_value_changed("weighbridge_ticket"):
			made = doc.purchase_receipt or doc.purchase_invoice or doc.delivery_note or doc.sales_invoice
			if made:
				frappe.throw(_("The weighbridge ticket cannot change after {0} is made for this vehicle").format(made))


def gate_entry_on_update(doc):
	before = doc.get_doc_before_save()
	old_ticket = before.weighbridge_ticket if before else None
	if not doc.weighbridge_ticket and doc.status in INSIDE and cint(doc.weighment_required) and has_tickets():
		t = find_ticket(doc)
		if t:
			frappe.db.set_value("Gate Entry", doc.name, "weighbridge_ticket", t, update_modified=False)
	refresh_gate_entry(doc.name)
	if old_ticket and old_ticket != frappe.db.get_value("Gate Entry", doc.name, "weighbridge_ticket"):
		stamp_ticket(old_ticket, None)


def gate_entry_on_trash(doc):
	if frappe.db.exists("Inward Quality Check", {"gate_entry": doc.name}):
		frappe.throw(_("Delete the Inward Quality Check of this vehicle first"))
	for dt, field in LINK_FIELD.items():
		if doc.get(field):
			frappe.throw(_("{0} {1} is made for this vehicle").format(_(dt), doc.get(field)))
	# the ticket points back at this gate entry; free it so the delete is not refused
	if doc.weighbridge_ticket:
		stamp_ticket(doc.weighbridge_ticket, None)


def gate_entry_after_delete(doc):
	if doc.weighbridge_ticket:
		stamp_ticket(doc.weighbridge_ticket, None)


def find_ticket(ge):
	"""The weighbridge ticket of this vehicle around its gate-in time that no other gate entry holds."""
	gate_in = get_datetime(ge.gate_in)
	rows = frappe.db.sql(
		"""select t.name from `tabWeighbridge Ticket` t
		where t.status != 'Cancelled' and t.ticket_date between %s and %s
			and not exists (select 1 from `tabGate Entry` g where g.weighbridge_ticket = t.name and g.name != %s)
			and replace(replace(upper(t.vehicle_no), ' ', ''), '-', '') = %s
		order by abs(timestampdiff(second, t.ticket_date, %s)) limit 1""",
		(add_to_date(gate_in, hours=-MATCH_HOURS), add_to_date(gate_in, hours=MATCH_HOURS), ge.name, ge.vehicle_no, gate_in))
	return rows[0][0] if rows else None


def refresh_gate_entry(name):
	"""Recompute status, weights and accepted quantity of a gate entry from its ticket and quality check."""
	if not name or not frappe.db.exists("Gate Entry", name):
		return
	ge = frappe.db.get_value("Gate Entry", name, ["status", "weighbridge_ticket"], as_dict=True)
	t = None
	if ge.weighbridge_ticket and has_tickets():
		t = frappe.db.get_value(TICKET, ge.weighbridge_ticket, ["name", "status", "gross_weight", "tare_weight", "net_weight"], as_dict=True)
	q = frappe.db.get_value("Inward Quality Check", {"gate_entry": name}, ["name", "result", "deduction_pct"], as_dict=True)
	if not q and t and frappe.db.get_value("Gate Entry", name, "entry_type") == "Inward":
		# a quality check made straight from the ticket, before this gate entry existed, now belongs to it
		loose = frappe.db.get_value("Inward Quality Check", {"weighbridge_ticket": t.name, "gate_entry": ["is", "not set"]})
		if loose:
			frappe.db.set_value("Inward Quality Check", loose, "gate_entry", name, update_modified=False)
			q = frappe.db.get_value("Inward Quality Check", loose, ["name", "result", "deduction_pct"], as_dict=True)
	if t:
		# a receipt or bill made straight from the ticket, before this gate entry existed, now belongs to it
		for dt, field in LINK_FIELD.items():
			if frappe.db.get_value("Gate Entry", name, field) or not frappe.get_meta(dt).has_field("rjc_weighbridge_ticket"):
				continue
			direct = frappe.db.get_value(dt, {"rjc_weighbridge_ticket": t.name, "docstatus": 1, "rjc_gate_entry": ["is", "not set"]})
			if direct:
				frappe.db.set_value("Gate Entry", name, field, direct, update_modified=False)
				frappe.db.set_value(dt, direct, "rjc_gate_entry", name, update_modified=False)
	weighed = bool(t and t.status == "Completed" and flt(t.net_weight) > 0)
	net_mt = flt(flt(t.net_weight) / 1000, 3) if weighed else 0
	vals = {
		"weighbridge_ticket": t.name if t else None,
		"gross_weight": flt(t.gross_weight) if t else 0,
		"tare_weight": flt(t.tare_weight) if t else 0,
		"net_weight": flt(t.net_weight) if weighed else 0,
		"net_weight_mt": net_mt,
		"quality_check": q.name if q else None,
		"quality_result": q.result if q else None,
		"deduction_pct": flt(q.deduction_pct) if q else 0,
		"accepted_qty_mt": 0 if (q and q.result == "Rejected") else flt(net_mt * (1 - flt(q.deduction_pct if q else 0) / 100), 3),
	}
	if ge.status not in ("Gate Out", "Cancelled"):
		vals["status"] = "Weighed" if weighed else "Weighing" if t else "At Gate"
	frappe.db.set_value("Gate Entry", name, vals, update_modified=False)
	if t:
		stamp_ticket(t.name, name)
	if q:
		frappe.db.set_value("Inward Quality Check", q.name, "weighbridge_ticket", t.name if t else None, update_modified=False)


# ---------------------------------------------------------------------------------------------- weighbridge ticket
def stamp_ticket(ticket, gate_entry):
	"""Show on the weighbridge ticket which gate entry, quality check and bill it belongs to.
	Only our own link fields are written; nothing the weighbridge sent is touched."""
	if not ticket or not has_tickets() or not frappe.db.exists(TICKET, ticket):
		return
	meta = frappe.get_meta(TICKET)
	vals = {}
	ge = frappe.db.get_value("Gate Entry", gate_entry, ["name", "quality_check", "quality_result", "purchase_receipt", "purchase_invoice",
		"delivery_note", "sales_invoice", "item_code", "supplier", "customer"], as_dict=True) if gate_entry else None
	own = {"rjc_gate_entry": "name", "rjc_quality_check": "quality_check", "rjc_quality_result": "quality_result", "rjc_purchase_receipt": "purchase_receipt",
		"rjc_purchase_invoice": "purchase_invoice", "rjc_delivery_note": "delivery_note", "rjc_sales_invoice": "sales_invoice"}
	for field, src in own.items():
		if meta.has_field(field):
			vals[field] = ge.get(src) if ge else None
			if not vals[field] and field in TICKET_DOC_FIELD:
				# a receipt or bill on which the ticket number was entered directly
				vals[field] = ticket_doc(ticket, TICKET_DOC_FIELD[field])
	if not ge:
		# a quality check made straight from the ticket stays on it
		q = frappe.db.get_value("Inward Quality Check", {"weighbridge_ticket": ticket, "gate_entry": ["is", "not set"]}, ["name", "result"], as_dict=True)
		if q:
			for field, value in (("rjc_quality_check", q.name), ("rjc_quality_result", q.result)):
				if meta.has_field(field):
					vals[field] = value
	if ge:
		cur = frappe.db.get_value(TICKET, ticket, ["item_code", "party"], as_dict=True)
		if meta.has_field("item_code") and ge.item_code and not cur.item_code:
			vals["item_code"] = ge.item_code
		if meta.has_field("party") and not cur.party and (ge.supplier or ge.customer):
			vals["party_type"] = "Supplier" if ge.supplier else "Customer"
			vals["party"] = ge.supplier or ge.customer
	if vals:
		frappe.db.set_value(TICKET, ticket, vals, update_modified=False)


def ticket_doc(ticket, doctype):
	"""The receipt, bill, delivery note or invoice that carries this ticket number: the submitted one, else the latest draft."""
	if not frappe.get_meta(doctype).has_field("rjc_weighbridge_ticket"):
		return None
	rows = frappe.db.sql("select name from `tab{0}` where rjc_weighbridge_ticket = %s and docstatus < 2 order by docstatus desc, creation desc limit 1".format(doctype), ticket)
	return rows[0][0] if rows else None


def restamp_ticket(ticket):
	"""Write again on the ticket which gate entry, quality check, receipt and bill it belongs to."""
	if ticket and has_tickets():
		stamp_ticket(ticket, frappe.db.get_value("Gate Entry", {"weighbridge_ticket": ticket, "status": ["!=", "Cancelled"]}))


def ticket_changed(doc, method=None):
	"""Runs whenever the weighbridge software adds or updates a ticket. It must never stop that update."""
	try:
		ge = frappe.db.get_value("Gate Entry", {"weighbridge_ticket": doc.name})
		if not ge and doc.get("status") != "Cancelled" and doc.get("vehicle_no") and doc.get("ticket_date"):
			at = get_datetime(doc.ticket_date)
			rows = frappe.db.sql(
				"""select name from `tabGate Entry` where vehicle_no = %s and status = 'At Gate' and weighment_required = 1
					and ifnull(weighbridge_ticket, '') = '' and gate_in between %s and %s
				order by abs(timestampdiff(second, gate_in, %s)) limit 1""",
				(clean_vehicle_no(doc.vehicle_no), add_to_date(at, hours=-MATCH_HOURS), add_to_date(at, hours=MATCH_HOURS), at))
			if rows:
				ge = rows[0][0]
				frappe.db.set_value("Gate Entry", ge, "weighbridge_ticket", doc.name, update_modified=False)
		if ge:
			refresh_gate_entry(ge)
	except Exception:
		frappe.log_error(title="RJC gate flow: weighbridge ticket {0} could not be tied to a gate entry".format(doc.name))


def ticket_on_trash(doc, method=None):
	"""If the weighbridge software deletes a ticket, the gate entry lets go of it so the delete is never refused."""
	try:
		for ge in frappe.get_all("Gate Entry", {"weighbridge_ticket": doc.name}, pluck="name"):
			frappe.db.set_value("Gate Entry", ge, "weighbridge_ticket", None, update_modified=False)
			refresh_gate_entry(ge)
		for qc in frappe.get_all("Inward Quality Check", {"weighbridge_ticket": doc.name}, pluck="name"):
			frappe.db.set_value("Inward Quality Check", qc, "weighbridge_ticket", None, update_modified=False)
		# receipts and bills keep the vehicle and weights they took from the ticket, only the link to it goes
		for dt in LINK_FIELD:
			if frappe.get_meta(dt).has_field("rjc_weighbridge_ticket"):
				for name in frappe.get_all(dt, {"rjc_weighbridge_ticket": doc.name}, pluck="name"):
					frappe.db.set_value(dt, name, "rjc_weighbridge_ticket", None, update_modified=False)
	except Exception:
		frappe.log_error(title="RJC gate flow: weighbridge ticket {0} could not be released on delete".format(doc.name))


@frappe.whitelist()
def link_ticket(gate_entry):
	"""Look again for this vehicle's weighbridge ticket."""
	ge = frappe.get_doc("Gate Entry", gate_entry)
	ge.check_permission("write")
	if not ge.weighbridge_ticket:
		t = find_ticket(ge)
		if not t:
			frappe.throw(_("No weighbridge ticket found for vehicle {0} within {1} hours of gate in. Choose the ticket by hand in the Weighbridge Ticket field.").format(ge.vehicle_no, MATCH_HOURS))
		frappe.db.set_value("Gate Entry", ge.name, "weighbridge_ticket", t, update_modified=False)
	refresh_gate_entry(ge.name)
	return info(ge.name)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def ticket_query(doctype, txt, searchfield, start, page_len, filters):
	"""Weighbridge tickets that no gate entry holds yet, this vehicle's first."""
	filters = frappe._dict(filters or {})
	return frappe.db.sql(
		"""select t.name, t.vehicle_no, concat(date_format(t.ticket_date, '%%d-%%m-%%Y %%H:%%i'), ', ', t.status, ', net ', round(t.net_weight), ' kg'),
			ifnull(t.material_name, ''), ifnull(t.supplier_name, '')
		from `tabWeighbridge Ticket` t
		where t.status != 'Cancelled' and (t.name like %(txt)s or t.vehicle_no like %(txt)s or t.supplier_name like %(txt)s or t.material_name like %(txt)s)
			and not exists (select 1 from `tabGate Entry` g where g.weighbridge_ticket = t.name and g.name != %(me)s)
		order by (replace(replace(upper(t.vehicle_no), ' ', ''), '-', '') = %(veh)s) desc, t.ticket_date desc limit %(start)s, %(page_len)s""",
		{"txt": "%" + (txt or "") + "%", "me": filters.get("gate_entry") or "", "veh": clean_vehicle_no(filters.get("vehicle_no")),
			"start": cint(start), "page_len": cint(page_len) or 20})


@frappe.whitelist()
def gate_entry_from_ticket(ticket):
	"""Values for a new gate entry of a vehicle that was weighed before security entered it."""
	frappe.has_permission("Gate Entry", "create", throw=True)
	t = frappe.get_doc(TICKET, ticket)
	ge = frappe.db.get_value("Gate Entry", {"weighbridge_ticket": t.name})
	if ge:
		frappe.throw(_("This ticket is already on Gate Entry {0}").format(ge))
	vals = {"weighbridge_ticket": t.name, "vehicle_no": clean_vehicle_no(t.vehicle_no), "driver_name": t.get("driver_name"),
		"gate_in": t.get("first_weight_at") or t.get("ticket_date"), "entry_type": "Outward" if t.get("direction") == "Outward" else "Inward",
		"party_name": t.get("supplier_name"), "material_description": t.get("material_name"), "item_code": t.get("item_code")}
	if t.get("party") and t.get("party_type") in ("Supplier", "Customer"):
		vals[t.party_type.lower()] = t.party
	elif t.get("supplier_name"):
		key = "customer" if vals["entry_type"] == "Outward" else "supplier"
		hit = match_party("Customer" if key == "customer" else "Supplier", t.supplier_name)
		if hit:
			vals[key] = hit
	return vals


def _plain(s):
	return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def match_party(doctype, name):
	"""The weighbridge software keeps its own party names. Find the one party here whose name is the same once
	spaces, dots and capitals are ignored (also trying the name without a trailing ' - PLACE'). No guess if unsure."""
	field = "customer_name" if doctype == "Customer" else "supplier_name"
	wanted = {_plain(name), _plain(name.split(" - ")[0])} - {""}
	hits = [r.name for r in frappe.get_all(doctype, filters={"disabled": 0}, fields=["name", field]) if _plain(r.get(field)) in wanted or _plain(r.name) in wanted]
	return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------------------------------------- lab
def match_item(name, code=None):
	"""The weighbridge software keeps its own material names. Find the one item here that is the same once spaces,
	dashes and capitals are ignored, or the one item whose name starts with the material name. No guess if unsure."""
	wanted = _plain(name)
	if not wanted and not code:
		return None
	items = frappe.get_all("Item", filters={"disabled": 0, "has_variants": 0}, fields=["name", "item_name"])
	exact = [i.name for i in items if (code and i.name == code) or (wanted and wanted in (_plain(i.item_name), _plain(i.name)))]
	if exact:
		return exact[0] if len(exact) == 1 else None
	if len(wanted) < 4:
		return None
	starts = [i.name for i in items if _plain(i.item_name).startswith(wanted)]
	return starts[0] if len(starts) == 1 else None


def ticket_item(ticket):
	"""Item of a weighbridge ticket: the one set on it, else the one chosen before for the same material, else by name."""
	if not ticket or not has_tickets():
		return None
	t = frappe.db.get_value(TICKET, ticket, ["item_code", "material_code", "material_name"], as_dict=True)
	if not t:
		return None
	if t.item_code:
		return t.item_code
	if t.material_name:
		known = frappe.db.sql("""select item_code from `tabWeighbridge Ticket` where material_name = %s and ifnull(item_code, '') != ''
			order by ticket_date desc limit 1""", t.material_name)
		if known and frappe.db.exists("Item", known[0][0]):
			return known[0][0]
	return match_item(t.material_name, t.material_code)


@frappe.whitelist()
def load_template(item_code=None, template=None, gate_entry=None, ticket=None):
	"""Test parameters and limits from the item's standard Quality Inspection Template.

	If the item has none, the grain or coal template is picked from the gate entry's material category.
	"""
	frappe.has_permission("Inward Quality Check", "read", throw=True)
	if ticket and not has_tickets():
		ticket = None
	if not item_code and ticket:
		item_code = ticket_item(ticket)
	template = template or (frappe.db.get_value("Item", item_code, "quality_inspection_template") if item_code else None)
	if not template and gate_entry:
		category = frappe.db.get_value("Gate Entry", gate_entry, "material_category")
		name = {"Broken Rice": "Grain Analysis", "Maize": "Grain Analysis", "Coal": "Coal Analysis"}.get(category)
		if name and frappe.db.exists("Quality Inspection Template", name):
			template = name
	if not template and ticket:
		material = (frappe.db.get_value(TICKET, ticket, "material_name") or "").lower()
		name = "Coal Analysis" if "coal" in material else "Grain Analysis" if any(w in material for w in ("rice", "maize", "grain")) else None
		if name and frappe.db.exists("Quality Inspection Template", name):
			template = name
	if not template:
		return {"template": None, "rows": []}
	rows = frappe.get_all("Item Quality Inspection Parameter", filters={"parent": template, "parenttype": "Quality Inspection Template"},
		fields=["specification", "value", "numeric", "min_value", "max_value"], order_by="idx")
	return {"template": template, "rows": [{"parameter": r.specification, "acceptance": r.value, "numeric": cint(r.numeric),
		"min_value": r.min_value, "max_value": r.max_value} for r in rows]}


def quality_ticket(doc):
	"""A quality check is made from the weighbridge ticket. The ticket decides the gate entry: the gate entry that
	holds this ticket, or none. Without a gate entry, vehicle, party and item come from the ticket.
	A check opened from a gate entry that has no ticket yet keeps that gate entry."""
	if not doc.weighbridge_ticket or not has_tickets():
		if not doc.gate_entry and doc.is_new():
			frappe.throw(_("Choose the Weighbridge Ticket of the vehicle"))
		return
	t = frappe.db.get_value(TICKET, doc.weighbridge_ticket, ["name", "status", "direction", "vehicle_no", "supplier_name", "party_type", "party"],
		as_dict=True)
	if not t:
		frappe.throw(_("Weighbridge Ticket {0} not found").format(doc.weighbridge_ticket))
	ge = frappe.db.get_value("Gate Entry", {"weighbridge_ticket": t.name, "status": ["!=", "Cancelled"]})
	doc.gate_entry = ge
	if ge:
		# set here, after the framework has fetched linked values, so the gate entry's values are filled by hand
		g = frappe.db.get_value("Gate Entry", ge, ["vehicle_no", "supplier", "party_name", "item_code"], as_dict=True)
		doc.vehicle_no, doc.supplier, doc.party_name = g.vehicle_no, g.supplier, g.party_name
		if not doc.item_code:
			doc.item_code = g.item_code or ticket_item(t.name)
	else:
		if t.status == "Cancelled":
			frappe.throw(_("Weighbridge Ticket {0} is cancelled").format(t.name))
		if t.direction == "Outward":
			frappe.throw(_("Weighbridge Ticket {0} is an outward vehicle; this quality check is for incoming material").format(t.name))
		other = frappe.db.get_value("Inward Quality Check", {"weighbridge_ticket": t.name, "name": ["!=", doc.name or ""]})
		if other:
			frappe.throw(_("Weighbridge Ticket {0} already has quality check {1}").format(t.name, other))
		doc.vehicle_no = clean_vehicle_no(t.vehicle_no)
		doc.party_name = t.supplier_name
		if t.party_type == "Supplier" and t.party:
			doc.supplier = t.party
		else:
			doc.supplier = match_party("Supplier", t.supplier_name) if t.supplier_name else None
		if not doc.item_code:
			doc.item_code = ticket_item(t.name)
	if doc.item_code:
		doc.item_name = frappe.db.get_value("Item", doc.item_code, "item_name")


def quality_ticket_stamp(doc, clear=False):
	"""A quality check made straight from a ticket shows on that ticket. With a gate entry, refresh_gate_entry does this."""
	if not has_tickets():
		return
	meta = frappe.get_meta(TICKET)
	fields = [f for f in ("rjc_quality_check", "rjc_quality_result") if meta.has_field(f)]
	if not fields:
		return
	before = doc.get_doc_before_save() if not clear else None
	if before and before.weighbridge_ticket and before.weighbridge_ticket != doc.weighbridge_ticket and not before.gate_entry:
		# the check moved to another ticket: the old ticket lets go of it
		if frappe.db.get_value(TICKET, before.weighbridge_ticket, "rjc_quality_check") == doc.name:
			frappe.db.set_value(TICKET, before.weighbridge_ticket, {f: None for f in fields}, update_modified=False)
	if doc.gate_entry or not doc.weighbridge_ticket or not frappe.db.exists(TICKET, doc.weighbridge_ticket):
		return
	vals = {"rjc_quality_check": None if clear else doc.name, "rjc_quality_result": None if clear else doc.result}
	vals = {f: vals[f] for f in fields}
	if not clear and doc.item_code and meta.has_field("item_code") and not frappe.db.get_value(TICKET, doc.weighbridge_ticket, "item_code"):
		vals["item_code"] = doc.item_code
	frappe.db.set_value(TICKET, doc.weighbridge_ticket, vals, update_modified=False)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def employee_query(doctype, txt, searchfield, start, page_len, filters):
	"""Active employees for Tested By. The lab staff need no access to the HR records for this."""
	frappe.has_permission("Inward Quality Check", "read", throw=True)
	return frappe.db.sql(
		"""select name, employee_name, ifnull(designation, '') from `tabEmployee`
		where status = 'Active' and (name like %(txt)s or employee_name like %(txt)s)
		order by employee_name limit %(start)s, %(page_len)s""",
		{"txt": "%" + (txt or "") + "%", "start": cint(start), "page_len": cint(page_len) or 20})


@frappe.whitelist()
def quality_defaults():
	"""The employee record of the person who is logged in, for Tested By."""
	frappe.has_permission("Inward Quality Check", "read", throw=True)
	emp = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, ["name", "employee_name"], as_dict=True)
	return {"tested_by": emp.name if emp else None, "tested_by_name": emp.employee_name if emp else None}


@frappe.whitelist()
def employee_name(employee):
	frappe.has_permission("Inward Quality Check", "read", throw=True)
	return frappe.db.get_value("Employee", employee, "employee_name")


@frappe.whitelist()
def quality_ticket_details(ticket):
	"""What a new quality check takes from the chosen weighbridge ticket."""
	frappe.has_permission("Inward Quality Check", "read", throw=True)
	t = frappe.db.get_value(TICKET, ticket, ["name", "vehicle_no", "supplier_name", "material_name", "item_code", "party_type", "party"], as_dict=True)
	if not t:
		return {}
	supplier = t.party if (t.party_type == "Supplier" and t.party) else (match_party("Supplier", t.supplier_name) if t.supplier_name else None)
	return {"gate_entry": frappe.db.get_value("Gate Entry", {"weighbridge_ticket": t.name, "status": ["!=", "Cancelled"]}),
		"vehicle_no": clean_vehicle_no(t.vehicle_no), "party_name": t.supplier_name, "supplier": supplier, "item_code": ticket_item(t.name),
		"material_name": t.material_name}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def quality_ticket_query(doctype, txt, searchfield, start, page_len, filters):
	"""Weighbridge tickets of incoming vehicles that have no quality check yet, newest first."""
	filters = frappe._dict(filters or {})
	return frappe.db.sql(
		"""select t.name, t.vehicle_no, concat(date_format(t.ticket_date, '%%d-%%m-%%Y %%H:%%i'), ', ', t.status, ', net ', round(t.net_weight), ' kg'),
			ifnull(t.material_name, ''), ifnull(t.supplier_name, '')
		from `tabWeighbridge Ticket` t
		where t.status != 'Cancelled' and ifnull(t.direction, '') != 'Outward'
			and (t.name like %(txt)s or t.vehicle_no like %(txt)s or t.supplier_name like %(txt)s or t.material_name like %(txt)s)
			and not exists (select 1 from `tabInward Quality Check` q where q.weighbridge_ticket = t.name and q.name != %(me)s)
		order by t.ticket_date desc limit %(start)s, %(page_len)s""",
		{"txt": "%" + (txt or "") + "%", "me": filters.get("quality_check") or "", "start": cint(start), "page_len": cint(page_len) or 20})


def quality_validate(doc):
	quality_ticket(doc)
	ge = frappe._dict()
	if doc.gate_entry:
		if frappe.db.exists("Inward Quality Check", {"gate_entry": doc.gate_entry, "name": ["!=", doc.name or ""]}):
			frappe.throw(_("Gate Entry {0} already has a quality check").format(doc.gate_entry))
		ge = frappe.db.get_value("Gate Entry", doc.gate_entry, ["company", "entry_type", "status", "purchase_receipt", "purchase_invoice"], as_dict=True)
		if ge.entry_type != "Inward":
			frappe.throw(_("{0} is an outward vehicle; this quality check is for incoming material").format(doc.gate_entry))
		if doc.is_new() and ge.status == "Cancelled":
			frappe.throw(_("Gate Entry {0} is cancelled").format(doc.gate_entry))
	if not doc.company:
		doc.company = ge.company or default_company()
	if not doc.readings:
		frappe.throw(_("Enter at least one test reading"))
	failed = 0
	for r in doc.readings:
		if cint(r.numeric):
			v, lo, hi = flt(r.reading), flt(r.min_value), flt(r.max_value)
			r.status = "Rejected" if (lo and v < lo) or (hi and v > hi) else "Accepted"
		elif not r.status:
			r.status = "Accepted"
		failed += r.status == "Rejected"
	if flt(doc.deduction_pct) < 0 or flt(doc.deduction_pct) >= 100:
		frappe.throw(_("Weight Deduction % must be between 0 and 100"))
	if failed and not cint(doc.accept_with_deviation):
		doc.result = "Rejected"
		doc.deduction_pct = 0
	elif flt(doc.deduction_pct):
		doc.result = "Accepted with Deduction"
	elif failed:
		doc.result = "Accepted with Deviation"
	else:
		doc.result = "Accepted"
	if failed and cint(doc.accept_with_deviation) and not (doc.remarks or "").strip():
		frappe.throw(_("Write in Remarks why this load is accepted although a test failed"))
	made = ge.purchase_receipt or ge.purchase_invoice
	if made:
		before = doc.get_doc_before_save()
		if not before and doc.result == "Rejected":
			frappe.throw(_("{0} is already made for this vehicle; a rejected result cannot be recorded now").format(made))
		if before and (before.result != doc.result or flt(before.deduction_pct) != flt(doc.deduction_pct)):
			frappe.throw(_("{0} is already made for this vehicle; the test result cannot change").format(made))


def quality_on_trash(doc):
	if not doc.gate_entry:
		# the ticket lets go of this check first, so its link does not refuse the delete
		quality_ticket_stamp(doc, clear=True)
		return
	made = frappe.db.get_value("Gate Entry", doc.gate_entry, ["purchase_receipt", "purchase_invoice"])
	if made and (made[0] or made[1]):
		frappe.throw(_("{0} is made for this vehicle; its quality check cannot be deleted").format(made[0] or made[1]))


# ---------------------------------------------------------------------------------------------- receipts, bills, invoices
def _gate_fields(doc, ge):
	doc.rjc_weighbridge_ticket = ge.weighbridge_ticket if flt(ge.net_weight) else None
	doc.rjc_vehicle_no = ge.vehicle_no
	doc.rjc_gross_weight = flt(ge.gross_weight) if flt(ge.net_weight) else 0
	doc.rjc_tare_weight = flt(ge.tare_weight) if flt(ge.net_weight) else 0
	doc.rjc_net_weight = flt(ge.net_weight)
	if doc.doctype in INWARD_DOCS:
		doc.rjc_quality_check = ge.quality_check
		doc.rjc_quality_result = ge.quality_result
		doc.rjc_deduction_pct = ge.deduction_pct


def _clear_gate_fields(doc):
	for f in ("rjc_weighbridge_ticket", "rjc_vehicle_no", "rjc_quality_check", "rjc_quality_result"):
		if doc.meta.has_field(f):
			doc.set(f, None)
	for f in ("rjc_gross_weight", "rjc_tare_weight", "rjc_net_weight", "rjc_deduction_pct"):
		if doc.meta.has_field(f):
			doc.set(f, 0)


def _ticket_fields(doc, t):
	"""Vehicle, weights and quality result straight from a weighbridge ticket that has no gate entry."""
	doc.rjc_vehicle_no = clean_vehicle_no(t.vehicle_no)
	doc.rjc_gross_weight = flt(t.gross_weight)
	doc.rjc_tare_weight = flt(t.tare_weight)
	doc.rjc_net_weight = flt(t.net_weight) if t.status == "Completed" else 0
	if doc.doctype in INWARD_DOCS:
		q = frappe.db.get_value("Inward Quality Check", {"weighbridge_ticket": t.name}, ["name", "result", "deduction_pct"], as_dict=True)
		doc.rjc_quality_check = q.name if q else None
		doc.rjc_quality_result = q.result if q else None
		doc.rjc_deduction_pct = flt(q.deduction_pct) if q else 0


def _ticket_free(doc):
	"""One weighbridge ticket goes on one receipt, one bill, one delivery note and one invoice."""
	ticket = doc.get("rjc_weighbridge_ticket")
	if not ticket:
		return
	other = frappe.db.get_value(doc.doctype, {"rjc_weighbridge_ticket": ticket, "docstatus": 1, "name": ["!=", doc.name or ""]})
	if other:
		frappe.throw(_("Weighbridge Ticket {0} is already on {1} {2}").format(ticket, _(doc.doctype), other))


def on_document_validate(doc, method=None):
	"""A receipt, bill, delivery note or invoice carries the vehicle's weighbridge ticket, weights and quality result.
	The user enters the weighbridge ticket number, or chooses the gate entry; each one brings the other."""
	if not doc.meta.has_field("rjc_gate_entry"):
		return
	if doc.get("is_return"):
		doc.rjc_gate_entry = None
		_clear_gate_fields(doc)
		return
	use_ticket = doc.meta.has_field("rjc_weighbridge_ticket") and has_tickets()
	if not doc.rjc_gate_entry and not (use_ticket and doc.rjc_weighbridge_ticket):
		# a bill made from a receipt belongs to the receipt's vehicle
		src = ("Purchase Receipt", "purchase_receipt") if doc.doctype == "Purchase Invoice" else (
			("Delivery Note", "delivery_note") if doc.doctype == "Sales Invoice" else None)
		names = {r.get(src[1]) for r in doc.items if r.get(src[1])} if src else set()
		if len(names) == 1:
			got = frappe.db.get_value(src[0], names.pop(), ["rjc_gate_entry", "rjc_weighbridge_ticket"] if use_ticket else ["rjc_gate_entry"], as_dict=True)
			doc.rjc_gate_entry = got.rjc_gate_entry
			if use_ticket and not got.rjc_gate_entry:
				doc.rjc_weighbridge_ticket = got.rjc_weighbridge_ticket
	if use_ticket and doc.rjc_weighbridge_ticket:
		before = doc.get_doc_before_save()
		ticket_new = not before or before.get("rjc_weighbridge_ticket") != doc.rjc_weighbridge_ticket
		gate_new = bool(doc.rjc_gate_entry) and (not before or before.get("rjc_gate_entry") != doc.rjc_gate_entry)
		if not doc.rjc_gate_entry or (ticket_new and not gate_new):
			# the ticket number was entered: its gate entry follows, if it has one
			doc.rjc_gate_entry = frappe.db.get_value("Gate Entry", {"weighbridge_ticket": doc.rjc_weighbridge_ticket, "status": ["!=", "Cancelled"]})
	movement = "Inward" if doc.doctype in INWARD_DOCS else "Outward"
	if not doc.rjc_gate_entry:
		ticket = doc.rjc_weighbridge_ticket if use_ticket else None
		_clear_gate_fields(doc)
		if not ticket:
			return
		t = frappe.db.get_value(TICKET, ticket, ["name", "status", "direction", "vehicle_no", "gross_weight", "tare_weight", "net_weight"], as_dict=True)
		if not t:
			frappe.throw(_("Weighbridge Ticket {0} not found").format(ticket))
		if t.status == "Cancelled":
			frappe.throw(_("Weighbridge Ticket {0} is cancelled").format(t.name))
		if t.direction in ("Inward", "Outward") and t.direction != movement:
			frappe.throw(_("Weighbridge Ticket {0} is an {1} vehicle").format(t.name, _(t.direction)))
		doc.rjc_weighbridge_ticket = t.name
		_ticket_fields(doc, t)
		_ticket_free(doc)
		if movement == "Inward" and doc.rjc_quality_result == "Rejected":
			frappe.throw(_("The load on Weighbridge Ticket {0} was rejected by the lab ({1}); it cannot be received or billed").format(t.name, doc.rjc_quality_check))
		return
	ge = frappe.get_doc("Gate Entry", doc.rjc_gate_entry)
	if ge.entry_type != movement:
		frappe.throw(_("Gate Entry {0} is an {1} vehicle").format(ge.name, _(ge.entry_type)))
	if ge.status == "Cancelled":
		frappe.throw(_("Gate Entry {0} is cancelled").format(ge.name))
	if movement == "Inward" and ge.supplier and ge.supplier != doc.supplier:
		frappe.throw(_("Gate Entry {0} is for {1}, not for the supplier on this document").format(ge.name, ge.party_name))
	if movement == "Outward" and ge.customer and ge.customer != doc.customer:
		frappe.throw(_("Gate Entry {0} is for {1}, not for the customer on this document").format(ge.name, ge.party_name))
	other = ge.get(LINK_FIELD[doc.doctype])
	if other and other != doc.name and frappe.db.get_value(doc.doctype, other, "docstatus") == 1:
		frappe.throw(_("Gate Entry {0} is already on {1} {2}").format(ge.name, _(doc.doctype), other))
	_gate_fields(doc, ge)
	if use_ticket:
		_ticket_free(doc)
	if movement == "Inward" and ge.quality_result == "Rejected":
		frappe.throw(_("The load on Gate Entry {0} was rejected by the lab ({1}); it cannot be received or billed").format(ge.name, ge.quality_check))


def on_document_update(doc, method=None):
	"""The weighbridge ticket shows the receipt or bill it is on, also while that is still a draft."""
	if not doc.meta.has_field("rjc_weighbridge_ticket"):
		return
	before = doc.get_doc_before_save()
	old = before.get("rjc_weighbridge_ticket") if before else None
	for ticket in {old, doc.get("rjc_weighbridge_ticket")} - {None, ""}:
		restamp_ticket(ticket)


def on_document_delete(doc, method=None):
	if doc.meta.has_field("rjc_weighbridge_ticket") and doc.get("rjc_weighbridge_ticket"):
		restamp_ticket(doc.rjc_weighbridge_ticket)


def on_document_submit(doc, method=None):
	if doc.get("is_return"):
		return
	if not doc.get("rjc_gate_entry"):
		if doc.get("rjc_weighbridge_ticket"):
			if not flt(doc.get("rjc_net_weight")):
				frappe.throw(_("Weighbridge Ticket {0} is not complete yet (gross and tare)").format(doc.rjc_weighbridge_ticket))
			restamp_ticket(doc.rjc_weighbridge_ticket)
		return
	ge = frappe.get_doc("Gate Entry", doc.rjc_gate_entry)
	if cint(ge.weighment_required) and not flt(ge.net_weight):
		frappe.throw(_("Gate Entry {0} has no completed weighbridge ticket (gross and tare) yet").format(ge.name))
	if doc.doctype in INWARD_DOCS and cint(ge.qc_required) and not ge.quality_check:
		frappe.throw(_("Gate Entry {0} needs the Inward Quality Check before this is submitted").format(ge.name))
	frappe.db.set_value("Gate Entry", ge.name, LINK_FIELD[doc.doctype], doc.name, update_modified=False)
	stamp_ticket(ge.weighbridge_ticket, ge.name)


def before_document_update_after_submit(doc, method=None):
	"""The weighbridge ticket can be entered on a receipt or bill that is already submitted (older ones):
	the same checks run and the same vehicle, weights and quality result are filled."""
	if doc.meta.has_field("rjc_gate_entry"):
		on_document_validate(doc)


def on_document_update_after_submit(doc, method=None):
	if not doc.meta.has_field("rjc_gate_entry") or doc.get("is_return"):
		return
	before = doc.get_doc_before_save()
	old_gate = before.get("rjc_gate_entry") if before else None
	old_ticket = before.get("rjc_weighbridge_ticket") if before else None
	if old_gate and old_gate != doc.get("rjc_gate_entry") and frappe.db.exists("Gate Entry", old_gate):
		# the earlier gate entry lets go of this document
		field = LINK_FIELD[doc.doctype]
		if frappe.db.get_value("Gate Entry", old_gate, field) == doc.name:
			frappe.db.set_value("Gate Entry", old_gate, field, None, update_modified=False)
	if doc.get("rjc_gate_entry") != old_gate or doc.get("rjc_weighbridge_ticket") != old_ticket:
		on_document_submit(doc)
	for ticket in {old_ticket, doc.get("rjc_weighbridge_ticket")} - {None, ""}:
		restamp_ticket(ticket)


def on_document_cancel(doc, method=None):
	if not doc.get("rjc_gate_entry") or not frappe.db.exists("Gate Entry", doc.rjc_gate_entry):
		if doc.get("rjc_weighbridge_ticket"):
			restamp_ticket(doc.rjc_weighbridge_ticket)
		return
	field = LINK_FIELD[doc.doctype]
	ge = frappe.db.get_value("Gate Entry", doc.rjc_gate_entry, [field, "weighbridge_ticket"], as_dict=True)
	if ge.get(field) == doc.name:
		frappe.db.set_value("Gate Entry", doc.rjc_gate_entry, field, None, update_modified=False)
		stamp_ticket(ge.weighbridge_ticket, doc.rjc_gate_entry)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def gate_entry_query(doctype, txt, searchfield, start, page_len, filters):
	"""Gate entries that can still be put on a receipt, bill, delivery note or invoice of this party."""
	filters = frappe._dict(filters or {})
	dt = filters.get("doctype")
	if dt not in LINK_FIELD:
		return []
	cond = ["g.entry_type = %(movement)s", "g.status != 'Cancelled'", "ifnull(g.{0}, '') = ''".format(LINK_FIELD[dt]), "ifnull(g.quality_result, '') != 'Rejected'",
		"(g.name like %(txt)s or g.vehicle_no like %(txt)s or g.party_name like %(txt)s or g.challan_no like %(txt)s)"]
	vals = {"movement": "Inward" if dt in INWARD_DOCS else "Outward", "txt": "%" + (txt or "") + "%", "start": cint(start), "page_len": cint(page_len) or 20}
	if filters.get("party"):
		cond.append("(g.{0} = %(party)s or ifnull(g.{0}, '') = '')".format("supplier" if dt in INWARD_DOCS else "customer"))
		vals["party"] = filters.party
	return frappe.db.sql(
		"""select g.name, g.vehicle_no, g.party_name, concat(date_format(g.gate_in, '%%d-%%m-%%Y'), ', net ', round(g.net_weight_mt, 3), ' MT'),
			ifnull(g.quality_result, '')
		from `tabGate Entry` g where {0} order by g.gate_in desc limit %(start)s, %(page_len)s""".format(" and ".join(cond)), vals)


@frappe.whitelist()
def gate_details(gate_entry, checked=False):
	"""What a receipt or bill shows when its gate entry is chosen."""
	if checked is not True:
		frappe.has_permission("Gate Entry", "read", throw=True)
	ge = frappe.get_doc("Gate Entry", gate_entry)
	weighed = bool(flt(ge.net_weight))
	return {"rjc_weighbridge_ticket": ge.weighbridge_ticket if weighed else None, "rjc_vehicle_no": ge.vehicle_no,
		"rjc_gross_weight": flt(ge.gross_weight) if weighed else 0, "rjc_tare_weight": flt(ge.tare_weight) if weighed else 0, "rjc_net_weight": flt(ge.net_weight),
		"rjc_quality_check": ge.quality_check, "rjc_quality_result": ge.quality_result, "rjc_deduction_pct": flt(ge.deduction_pct),
		"challan_no": ge.challan_no, "challan_date": ge.challan_date, "supplier": ge.supplier, "customer": ge.customer,
		"accepted_qty_mt": flt(ge.accepted_qty_mt), "item_code": ge.item_code}


@frappe.whitelist()
def ticket_details(ticket, doctype):
	"""What a receipt, bill, delivery note or invoice shows when the weighbridge ticket number is entered."""
	if doctype not in LINK_FIELD:
		return {}
	frappe.has_permission(doctype, "read", throw=True)
	ge = frappe.db.get_value("Gate Entry", {"weighbridge_ticket": ticket, "status": ["!=", "Cancelled"]})
	if ge:
		out = gate_details(ge, checked=True)
		out.update({"rjc_gate_entry": ge, "rjc_weighbridge_ticket": ticket})
		return out
	t = frappe.db.get_value(TICKET, ticket, ["name", "status", "direction", "vehicle_no", "gross_weight", "tare_weight", "net_weight"], as_dict=True)
	if not t:
		return {}
	d = frappe._dict(doctype=doctype)
	_ticket_fields(d, t)
	d.pop("doctype")
	d.update({"rjc_gate_entry": None, "rjc_weighbridge_ticket": t.name, "status": t.status, "direction": t.direction})
	return d


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def document_ticket_query(doctype, txt, searchfield, start, page_len, filters):
	"""Weighbridge tickets that can go on this receipt, bill, delivery note or invoice: right direction, not used on another one."""
	filters = frappe._dict(filters or {})
	dt = filters.get("doctype")
	if dt not in LINK_FIELD or not frappe.has_permission(dt, "read"):
		return []
	return frappe.db.sql(
		"""select t.name, t.vehicle_no, concat(date_format(t.ticket_date, '%%d-%%m-%%Y %%H:%%i'), ', ', t.status, ', net ', round(t.net_weight), ' kg'),
			ifnull(t.material_name, ''), ifnull(t.supplier_name, '')
		from `tabWeighbridge Ticket` t
		where t.status != 'Cancelled' and ifnull(t.direction, '') != %(wrong)s
			and (t.name like %(txt)s or t.vehicle_no like %(txt)s or t.supplier_name like %(txt)s or t.material_name like %(txt)s)
			and not exists (select 1 from `tab{0}` d where d.rjc_weighbridge_ticket = t.name and d.docstatus = 1 and d.name != %(me)s)
		order by t.ticket_date desc limit %(start)s, %(page_len)s""".format(dt),
		{"txt": "%" + (txt or "") + "%", "wrong": "Outward" if dt in INWARD_DOCS else "Inward", "me": filters.get("name") or "",
			"start": cint(start), "page_len": cint(page_len) or 20})


def _ready_inward(gate_entry, target):
	ge = frappe.get_doc("Gate Entry", gate_entry)
	if ge.entry_type != "Inward":
		frappe.throw(_("{0} is an outward vehicle").format(ge.name))
	if ge.status == "Cancelled":
		frappe.throw(_("{0} is cancelled").format(ge.name))
	if not ge.supplier:
		frappe.throw(_("Choose the Supplier on the gate entry first"))
	if not ge.item_code and not ge.purchase_order:
		frappe.throw(_("Choose the Item or the Purchase Order on the gate entry first"))
	if ge.get(LINK_FIELD[target]):
		frappe.throw(_("{0} {1} is already made").format(_(target), ge.get(LINK_FIELD[target])))
	if cint(ge.weighment_required) and not flt(ge.net_weight):
		frappe.throw(_("The weighbridge ticket of this vehicle is not complete yet (gross and tare)"))
	if cint(ge.qc_required) and not ge.quality_check:
		frappe.throw(_("Enter the Inward Quality Check first"))
	if ge.quality_result == "Rejected":
		frappe.throw(_("This load was rejected by the lab; nothing to receive"))
	return ge


def _weight_qty(ge, uom):
	"""The accepted weighbridge quantity in the item's unit; None when the item is not kept by weight."""
	mt = flt(ge.accepted_qty_mt)
	if not mt:
		return None
	u = (uom or "").strip().lower()
	if u in ("mt", "mts", "tonne", "tonnes", "ton", "metric ton"):
		return flt(mt, 3)
	if u in ("kg", "kgs", "kilogram"):
		return flt(mt * 1000, 0)
	if u in ("quintal", "qtl", "qtls"):
		return flt(mt * 10, 2)
	return None


def _fill_rows(doc, ge):
	if not ge.item_code:
		return
	rows = [r for r in doc.items if r.item_code == ge.item_code][:1]
	if not rows:
		frappe.throw(_("{0} is not pending on Purchase Order {1}").format(ge.item_code, ge.purchase_order))
	doc.set("items", rows)
	row = rows[0]
	row.idx = 1
	qty = _weight_qty(ge, row.get("uom") or row.get("stock_uom"))
	if qty:
		row.qty = qty
		if doc.doctype == "Purchase Receipt":
			row.received_qty = qty
		row.stock_qty = flt(qty * flt(row.get("conversion_factor") or 1), 3)


def _new_inward(gate_entry, target):
	ge = _ready_inward(gate_entry, target)
	if target == "Purchase Invoice" and ge.purchase_receipt:
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

		doc = make_purchase_invoice(ge.purchase_receipt)
	elif ge.purchase_order:
		from erpnext.buying.doctype.purchase_order import purchase_order as po

		doc = po.make_purchase_receipt(ge.purchase_order) if target == "Purchase Receipt" else po.make_purchase_invoice(ge.purchase_order)
		_fill_rows(doc, ge)
	else:
		doc = frappe.new_doc(target)
		doc.update({"supplier": ge.supplier, "company": ge.company})
		uom = frappe.db.get_value("Item", ge.item_code, "stock_uom")
		row = doc.append("items", {"item_code": ge.item_code, "qty": _weight_qty(ge, uom) or 1})
		if target == "Purchase Receipt":
			row.received_qty = row.qty
	doc.rjc_gate_entry = ge.name
	_gate_fields(doc, ge)
	if target == "Purchase Invoice":
		doc.bill_no = ge.challan_no or doc.get("bill_no")
		doc.bill_date = ge.challan_date or doc.get("bill_date")
	elif doc.meta.has_field("supplier_delivery_note") and ge.challan_no:
		doc.supplier_delivery_note = ge.challan_no
	if doc.meta.has_field("vehicle_no"):
		doc.vehicle_no = ge.vehicle_no
	# item details, taxes and totals for the quantity taken from the weighbridge
	doc.run_method("set_missing_values")
	doc.run_method("calculate_taxes_and_totals")
	return doc


@frappe.whitelist()
def make_purchase_receipt(gate_entry):
	"""A new, unsaved Purchase Receipt for this vehicle; the user reviews and saves it."""
	frappe.has_permission("Purchase Receipt", "create", throw=True)
	return _new_inward(gate_entry, "Purchase Receipt")


@frappe.whitelist()
def make_purchase_invoice(gate_entry):
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	return _new_inward(gate_entry, "Purchase Invoice")


# ---------------------------------------------------------------------------------------------- gate out
@frappe.whitelist()
def gate_out(gate_entry):
	ge = frappe.get_doc("Gate Entry", gate_entry)
	ge.check_permission("write")
	if ge.status in ("Gate Out", "Cancelled"):
		frappe.throw(_("{0} is already {1}").format(ge.name, ge.status))
	if cint(ge.weighment_required) and ge.status != "Weighed":
		frappe.throw(_("The weighbridge ticket of this vehicle is not complete yet (gross and tare). Untick Weighment Required if this vehicle is not weighed."))
	if cint(ge.qc_required) and not ge.quality_check:
		frappe.throw(_("The lab has not entered the quality check for this vehicle"))
	at = now_datetime()
	mins = cint(time_diff_in_seconds(at, get_datetime(ge.gate_in)) / 60)
	frappe.db.set_value("Gate Entry", ge.name, {"gate_out": at, "status": "Gate Out", "turnaround_minutes": max(mins, 0)})
	return info(ge.name)


@frappe.whitelist()
def cancel_gate_entry(gate_entry):
	"""A vehicle entered by mistake, or turned back before anything was received."""
	ge = frappe.get_doc("Gate Entry", gate_entry)
	ge.check_permission("write")
	for dt, field in LINK_FIELD.items():
		if ge.get(field):
			frappe.throw(_("{0} {1} is made for this vehicle").format(_(dt), ge.get(field)))
	ticket = ge.weighbridge_ticket
	frappe.db.set_value("Gate Entry", ge.name, {"status": "Cancelled", "weighbridge_ticket": None})
	if ticket:
		stamp_ticket(ticket, None)
	return "Cancelled"


# ---------------------------------------------------------------------------------------------- the trail shown on every form
def _fmt(dt):
	return frappe.utils.format_datetime(dt, "dd-MM-yyyy HH:mm") if dt else ""


def _step(key, label, done, detail="", dt=None, name=None, time="", bad=0, part=0):
	route = "/desk/{0}/{1}".format(frappe.scrub(dt).replace("_", "-"), name) if dt and name else ""
	return {"key": key, "label": label, "done": cint(done), "part": cint(part), "bad": cint(bad), "detail": detail or "", "time": time or "", "route": route}


@frappe.whitelist()
def info(gate_entry):
	"""Everything about one vehicle: the steps done, with a link on each, and what comes next."""
	frappe.has_permission("Gate Entry", "read", throw=True)
	ge = frappe.get_doc("Gate Entry", gate_entry)
	t = frappe.db.get_value(TICKET, ge.weighbridge_ticket, ["name", "status", "gross_weight", "tare_weight", "net_weight", "first_weight_at", "second_weight_at"],
		as_dict=True) if ge.weighbridge_ticket and has_tickets() else None
	q = frappe.db.get_value("Inward Quality Check", {"gate_entry": ge.name}, ["name", "result", "deduction_pct", "sample_time"], as_dict=True)
	inward = ge.entry_type == "Inward"
	steps = [_step("gate", "Gate entry", 1, ge.name, "Gate Entry", ge.name, _fmt(ge.gate_in))]
	weighed = bool(flt(ge.net_weight))
	if cint(ge.weighment_required) or t:
		if weighed:
			detail = "Net %.3f MT (ticket %s)" % (flt(ge.net_weight_mt), t.name)
		elif t:
			detail = "Ticket %s: first weight %d kg, second pending" % (t.name, max(flt(t.gross_weight), flt(t.tare_weight)))
		else:
			detail = "Waiting for the weighbridge"
		steps.append(_step("wb", "Weighbridge", weighed, detail, TICKET, t.name if t else None,
			_fmt((t.second_weight_at or t.first_weight_at) if t else None), part=bool(t) and not weighed))
	if inward and (cint(ge.qc_required) or q):
		steps.append(_step("qc", "Quality check", bool(q), ("%s%s" % (q.result, (", deduction %.2f%%" % q.deduction_pct) if flt(q.deduction_pct) else "")) if q else "",
			"Inward Quality Check", q.name if q else None, _fmt(q.sample_time) if q else "", bad=bool(q and q.result == "Rejected")))
	rejected = bool(q and q.result == "Rejected")
	docs = (("pr", "Purchase receipt", "Purchase Receipt"), ("pi", "Supplier bill", "Purchase Invoice")) if inward else (
		("dn", "Delivery note", "Delivery Note"), ("si", "Sales invoice", "Sales Invoice"))
	if not rejected:
		for key, label, dt in docs:
			name = ge.get(LINK_FIELD[dt])
			if name or key in ("pi", "si"):
				steps.append(_step(key, label, bool(name), name, dt, name))
	steps.append(_step("out", "Gate out", ge.status == "Gate Out", ("%d min in plant" % cint(ge.turnaround_minutes)) if ge.status == "Gate Out" else "",
		time=_fmt(ge.gate_out)))
	return {"name": ge.name, "status": ge.status, "entry_type": ge.entry_type, "steps": steps,
		"ticket": t.name if t else None, "weighed": cint(weighed), "quality_check": q.name if q else None, "rejected": cint(rejected),
		"weighment_required": cint(ge.weighment_required), "qc_required": cint(ge.qc_required),
		"can_receive": cint(inward and not rejected and bool(ge.supplier) and ge.status != "Cancelled"),
		"purchase_receipt": ge.purchase_receipt, "purchase_invoice": ge.purchase_invoice}
