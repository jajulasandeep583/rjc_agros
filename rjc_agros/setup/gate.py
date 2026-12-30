"""Site setup for the gate flow, run after install and after every migrate.

Rule for this file: it only ADDS what is missing and only updates things this app owns (fields named rjc_*).
It never touches print formats, letter heads, other apps' menus, or anything the users set up on the site.
A failing step is logged and does not stop the others or the migrate.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

APP = "rjc_agros"
MODULE = "RJC Agros"
SIDEBAR = "Gate & Weighbridge"
TICKET = "Weighbridge Ticket"
ROLES = ["RJC Security", "RJC Weighbridge", "RJC Lab"]


def run_all():
	failed = []
	for step in (roles, custom_fields, ticket_fields, purchase_order_link, document_links, ticket_readers, menu, quality_templates):
		try:
			step()
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			failed.append(step.__name__)
			frappe.log_error(title="RJC Agros gate setup step failed: " + step.__name__)
			print("  !! RJC Agros gate setup step FAILED:", step.__name__)
			print("     " + frappe.get_traceback().strip().splitlines()[-1])
	if not failed:
		print("  RJC Agros gate setup: ok")
	return failed


def roles():
	for r in ROLES:
		if not frappe.db.exists("Role", r):
			frappe.get_doc({"doctype": "Role", "role_name": r, "desk_access": 1}).insert(ignore_permissions=True)


def _gate_section(after, quality):
	rows = [
		dict(fieldname="rjc_gate_section", label="Weighbridge and Gate Entry", fieldtype="Section Break", insert_after=after, collapsible=1,
			collapsible_depends_on="eval:doc.rjc_weighbridge_ticket || doc.rjc_gate_entry"),
		dict(fieldname="rjc_weighbridge_ticket", label="Weighbridge Ticket", fieldtype="Link", options=TICKET, insert_after="rjc_gate_section",
			read_only=0, no_copy=1, in_standard_filter=1, allow_on_submit=0,
			description="Enter the weighbridge ticket number; the vehicle and its weights follow"),
		dict(fieldname="rjc_gate_entry", label="Gate Entry", fieldtype="Link", options="Gate Entry", insert_after="rjc_weighbridge_ticket", no_copy=1,
			in_standard_filter=1, allow_on_submit=0, description="Follows from the ticket, or choose the vehicle's gate entry"),
		dict(fieldname="rjc_vehicle_no", label="Vehicle No (Weighbridge)", fieldtype="Data", insert_after="rjc_gate_entry", read_only=1, no_copy=1),
		dict(fieldname="rjc_gate_col_1", fieldtype="Column Break", insert_after="rjc_vehicle_no"),
		dict(fieldname="rjc_gross_weight", label="Gross Weight (kg)", fieldtype="Float", precision="0", insert_after="rjc_gate_col_1", read_only=1, no_copy=1),
		dict(fieldname="rjc_tare_weight", label="Tare Weight (kg)", fieldtype="Float", precision="0", insert_after="rjc_gross_weight", read_only=1, no_copy=1),
		dict(fieldname="rjc_net_weight", label="Net Weight (kg)", fieldtype="Float", precision="0", insert_after="rjc_tare_weight", read_only=1, no_copy=1),
	]
	if quality:
		rows += [
			dict(fieldname="rjc_gate_col_2", fieldtype="Column Break", insert_after="rjc_net_weight"),
			dict(fieldname="rjc_quality_check", label="Inward Quality Check", fieldtype="Link", options="Inward Quality Check", insert_after="rjc_gate_col_2",
				read_only=1, no_copy=1),
			dict(fieldname="rjc_quality_result", label="Quality Result", fieldtype="Data", insert_after="rjc_quality_check", read_only=1, no_copy=1),
			dict(fieldname="rjc_deduction_pct", label="Weight Deduction %", fieldtype="Percent", insert_after="rjc_quality_result", read_only=1, no_copy=1),
		]
	for r in rows:
		r["module"] = MODULE
		# the ticket can also be entered on a receipt or bill that is already submitted (older documents);
		# the fields that follow from it must then be allowed to change as well
		if r["fieldtype"] not in ("Section Break", "Column Break"):
			r["allow_on_submit"] = 1
	return rows


def custom_fields():
	"""Gate entry, weighbridge and quality on Purchase Receipt, Purchase Invoice, Delivery Note and Sales Invoice."""
	if not frappe.db.exists("DocType", TICKET):
		# a site without the weighbridge ticket doctype still gets the gate entry link, without the ticket link
		fields = {dt: [r for r in _gate_section("items", q) if r["fieldname"] != "rjc_weighbridge_ticket"] for dt, q in
			(("Purchase Receipt", True), ("Purchase Invoice", True), ("Delivery Note", False), ("Sales Invoice", False))}
		for rows in fields.values():
			for r in rows:
				if r["fieldname"] == "rjc_gate_entry":
					r["insert_after"] = "rjc_gate_section"
	else:
		fields = {
			"Purchase Receipt": _gate_section("items", True),
			"Purchase Invoice": _gate_section("items", True),
			"Delivery Note": _gate_section("items", False),
			"Sales Invoice": _gate_section("items", False),
		}
	create_custom_fields(fields, ignore_validate=True, update=True)


TICKET_FIELDS = [
	dict(fieldname="rjc_sec_gate", fieldtype="Section Break", label="Gate Entry, Quality and Bill"),
	dict(fieldname="rjc_gate_entry", fieldtype="Link", label="Gate Entry", options="Gate Entry", read_only=1, no_copy=1, in_standard_filter=1),
	dict(fieldname="rjc_quality_check", fieldtype="Link", label="Inward Quality Check", options="Inward Quality Check", read_only=1, no_copy=1),
	dict(fieldname="rjc_quality_result", fieldtype="Data", label="Quality Result", read_only=1, no_copy=1, in_standard_filter=1),
	dict(fieldname="rjc_col_gate", fieldtype="Column Break"),
	dict(fieldname="rjc_purchase_receipt", fieldtype="Link", label="Purchase Receipt", options="Purchase Receipt", read_only=1, no_copy=1),
	dict(fieldname="rjc_purchase_invoice", fieldtype="Link", label="Purchase Invoice", options="Purchase Invoice", read_only=1, no_copy=1),
	dict(fieldname="rjc_delivery_note", fieldtype="Link", label="Delivery Note", options="Delivery Note", read_only=1, no_copy=1),
	dict(fieldname="rjc_sales_invoice", fieldtype="Link", label="Sales Invoice", options="Sales Invoice", read_only=1, no_copy=1),
]


def ticket_fields():
	"""The Weighbridge Ticket is the site's own doctype, filled by the weighbridge software. We add our link fields
	at the end of it, once. Its existing fields, names and permissions are not changed."""
	if not frappe.db.exists("DocType", TICKET):
		return
	if not frappe.db.get_value("DocType", TICKET, "custom"):
		rows = [dict(r, insert_after=(TICKET_FIELDS[i - 1]["fieldname"] if i else "remarks"), module=MODULE) for i, r in enumerate(TICKET_FIELDS)]
		create_custom_fields({TICKET: rows}, ignore_validate=True, update=True)
		return
	dt = frappe.get_doc("DocType", TICKET)
	have = {f.fieldname for f in dt.fields}
	have_links = {(l.link_doctype, l.link_fieldname) for l in dt.links}
	changed = False
	for r in TICKET_FIELDS:
		if r["fieldname"] not in have:
			dt.append("fields", r)
			changed = True
	for link_doctype, fieldname, group in (("Gate Entry", "weighbridge_ticket", "Gate"), ("Inward Quality Check", "weighbridge_ticket", "Quality"),
			("Purchase Receipt", "rjc_weighbridge_ticket", "Receipt and Bill"), ("Purchase Invoice", "rjc_weighbridge_ticket", "Receipt and Bill"),
			("Delivery Note", "rjc_weighbridge_ticket", "Dispatch and Invoice"), ("Sales Invoice", "rjc_weighbridge_ticket", "Dispatch and Invoice")):
		if (link_doctype, fieldname) not in have_links:
			dt.append("links", {"link_doctype": link_doctype, "link_fieldname": fieldname, "group": group})
			changed = True
	if changed:
		dt.flags.ignore_permissions = True
		dt.save()


def purchase_order_link():
	"""Purchase Order shows its gate entries under Connections."""
	if frappe.db.exists("DocType Link", {"parent": "Purchase Order", "link_doctype": "Gate Entry"}):
		return
	idx = frappe.db.count("DocType Link", {"parent": "Purchase Order"}) + 1
	frappe.get_doc({"doctype": "DocType Link", "parent": "Purchase Order", "parenttype": "Customize Form", "parentfield": "links", "idx": idx,
		"link_doctype": "Gate Entry", "link_fieldname": "purchase_order", "group": "Gate", "custom": 1}).db_insert()
	frappe.clear_cache(doctype="Purchase Order")


def _custom_link(parent, link_doctype, fieldname, group):
	if not frappe.db.exists("DocType", link_doctype) or frappe.db.exists("DocType Link", {"parent": parent, "link_doctype": link_doctype}):
		return
	idx = frappe.db.count("DocType Link", {"parent": parent}) + 1
	frappe.get_doc({"doctype": "DocType Link", "parent": parent, "parenttype": "Customize Form", "parentfield": "links", "idx": idx,
		"link_doctype": link_doctype, "link_fieldname": fieldname, "group": group, "custom": 1}).db_insert()
	frappe.clear_cache(doctype=parent)


def document_links():
	"""Receipt, bill, delivery note and invoice show their weighbridge ticket and gate entry under Connections."""
	for parent, field in (("Purchase Receipt", "purchase_receipt"), ("Purchase Invoice", "purchase_invoice"),
			("Delivery Note", "delivery_note"), ("Sales Invoice", "sales_invoice")):
		_custom_link(parent, TICKET, "rjc_" + field, "Weighbridge")
		_custom_link(parent, "Gate Entry", field, "Weighbridge")


TICKET_READERS = ["Purchase User", "Purchase Manager", "Accounts User", "Accounts Manager", "Sales User", "Sales Manager"]


def ticket_readers():
	"""The people who make receipts and bills must be able to read a weighbridge ticket to enter its number.
	Read only, added once for roles that have no rule on the ticket yet; existing rules are not changed."""
	if not frappe.db.exists("DocType", TICKET) or frappe.db.get_global("rjc_agros_ticket_readers_added"):
		return
	table = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": TICKET}) else "DocPerm"
	have = set(frappe.get_all(table, filters={"parent": TICKET}, pluck="role"))
	rows = [r for r in TICKET_READERS if r not in have and frappe.db.exists("Role", r)]
	perm = {"permlevel": 0, "read": 1, "select": 1, "report": 1, "print": 1, "export": 0, "write": 0, "create": 0, "delete": 0}
	if table == "Custom DocPerm":
		for r in rows:
			frappe.get_doc(dict(perm, doctype="Custom DocPerm", parent=TICKET, role=r)).insert(ignore_permissions=True)
	elif rows and frappe.db.get_value("DocType", TICKET, "custom"):
		dt = frappe.get_doc("DocType", TICKET)
		for r in rows:
			dt.append("permissions", dict(perm, role=r))
		dt.flags.ignore_permissions = True
		dt.save()
	frappe.clear_cache(doctype=TICKET)
	frappe.db.set_global("rjc_agros_ticket_readers_added", "1")


# ------------------------------------------------------------------------------------------------ menu
MENU = [
	("Daily", [
		("DocType", "Gate Entry", "Gate Entry", "door-open"),
		("DocType", TICKET, "Weighbridge Ticket", "scale"),
		("DocType", "Inward Quality Check", "Inward Quality Check", "flask-conical"),
		("DocType", "Visitor Register", "Visitor Register", "id-card"),
	]),
	("Reports", [
		("Report", "Gate Entry Register", "Gate Entry Register", "notebook-tabs"),
		("Report", "Weighbridge Register", "Weighbridge Register", "list-checks"),
		("Report", "Inward Quality Register", "Inward Quality Register", "badge-check"),
	]),
]

QC_SIDEBAR = "Quality Check"
QC_MENU = [
	("Reports", [
		("Report", "Inward Quality Register", "Inward Quality Register", "badge-check"),
		("Report", "Gate Entry Register", "Gate Entry Register", "notebook-tabs"),
	]),
	("Setup", [
		("DocType", "Quality Inspection Template", "Quality Test Templates", "clipboard-list"),
		("DocType", "Quality Inspection Parameter", "Quality Tests", "test-tube"),
	]),
]

# (side menu, icon, first link, sections)
SIDEBARS = [
	(SIDEBAR, "scale", ("DocType", "Gate Entry", "Gate Entry", "door-open"), MENU),
	(QC_SIDEBAR, "flask-conical", ("DocType", "Inward Quality Check", "Inward Quality Check", "flask-conical"), QC_MENU),
]


def _row(lt, lto, label, icon, child):
	return {"type": "Link", "label": label, "link_type": lt, "link_to": lto, "icon": icon, "child": child, "open_in_new_tab": 0}


def menu():
	"""A 'Gate & Weighbridge' side menu and its icon, made once. After that it belongs to the site:
	whatever the users add, hide or rearrange there is never overwritten by an update."""
	if not frappe.db.exists("DocType", "Sidebar") or not frappe.db.exists("DocType", "Dock"):
		return
	made = []
	for title, icon, home, sections in SIDEBARS:
		if frappe.db.exists("Sidebar", title):
			continue
		sb = frappe.new_doc("Sidebar")
		sb.title = title
		sb.module = MODULE
		sb.app = APP
		sb.header_icon = icon
		sb.standard = 0
		sb.append("items", _row(home[0], home[1], home[2], home[3], 0))
		for section, links in sections:
			block = [_row(lt, lto, label, ic, 1) for lt, lto, label, ic in links if frappe.db.exists(lt, lto) and (lt, lto) != home[:2]]
			if block:
				sb.append("items", {"type": "Section Break", "label": section, "indent": 0, "collapsible": 1, "keep_closed": 0, "icon": "", "child": 0,
					"open_in_new_tab": 0})
				for b in block:
					sb.append("items", b)
		sb.insert(ignore_permissions=True)
		made.append((title, icon))
	dock = frappe.db.get_value("Dock", {"app": APP, "user": ["in", ["", None]]})
	if not dock:
		d = frappe.new_doc("Dock")
		d.app = APP
		d.user = ""
		d.standard = 0
		for title, icon, _home, _sections in SIDEBARS:
			d.append("items", {"link_type": "Sidebar", "link_to": title, "title": title, "icon": icon, "added": 0, "hidden": 0})
		d.insert(ignore_permissions=True)
	elif made:
		# a side menu made just now gets its icon; icons the users removed or hid earlier are left as they are
		d = frappe.get_doc("Dock", dock)
		have = {i.link_to for i in d.items}
		for title, icon in made:
			if title not in have:
				d.append("items", {"link_type": "Sidebar", "link_to": title, "title": title, "icon": icon, "added": 0, "hidden": 0})
		d.save(ignore_permissions=True)


# ---------------------------------------------------------------------------------------------- inward test lists
# Two lists only, same tests as the plant lab sheets: one for grain (broken rice, maize), one for coal.
# Loaded ONCE: afterwards the lab owns them on the site - changes or deletions there are never touched again.
# No limits are set here; the lab can put Min / Max on the template if it wants automatic pass / fail.
_GRAIN = ["Moisture %", "Starch %", "Foreign Matter %", "Protein %", "Dust %", "Stone %", "Chalky %", "Black Grains %",
	"Paddy %", "Under Sized %", "Discoloured %"]
_COAL = ["Total Moisture (TM) %", "Inherent Moisture (IM) %", "Surface Moisture (SM) %", "Volatile Matter (VM) %", "Ash %",
	"Fixed Carbon (FC) %", "Fines %", "GCV ARB (kcal/kg)", "GCV ADB (kcal/kg)", "NCV ARB (kcal/kg)", "NCV ADB (kcal/kg)"]
# template -> (tests, item codes)
QC_TEMPLATES = {
	"Grain Analysis": (_GRAIN, ["RM0001", "RM0002", "GENE0006", "STO-ITEM-2026-00018"]),
	"Coal Analysis": (_COAL, ["RM0003"]),
}
QC_SEEDED = "rjc_agros_qc_templates_loaded"


def quality_templates():
	if frappe.db.get_global(QC_SEEDED):
		return
	for name, (tests, items) in QC_TEMPLATES.items():
		if not frappe.db.exists("Quality Inspection Template", name):
			for t in tests:
				if not frappe.db.exists("Quality Inspection Parameter", t):
					frappe.get_doc({"doctype": "Quality Inspection Parameter", "parameter": t}).insert(ignore_permissions=True)
			frappe.get_doc({"doctype": "Quality Inspection Template", "quality_inspection_template_name": name,
				"item_quality_inspection_parameter": [{"specification": t, "numeric": 1} for t in tests]}).insert(ignore_permissions=True)
		for c in items:
			if frappe.db.exists("Item", c) and not frappe.db.get_value("Item", c, "quality_inspection_template"):
				frappe.db.set_value("Item", c, "quality_inspection_template", name, update_modified=False)
	frappe.db.set_global(QC_SEEDED, "1")
