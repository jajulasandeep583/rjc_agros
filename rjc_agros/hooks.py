app_name = "rjc_agros"
app_title = "RJC Agros"
app_publisher = "MIDHUNATECH"
app_description = "RJC Agros Limited customisations"
app_email = "aimidhunatech@gmail.com"
app_license = "mit"

# Gate & Weighbridge tile on the desk
add_to_apps_screen = [
	{
		"name": "rjc_agros",
		"logo": "/assets/rjc_agros/images/gate-weighbridge.svg",
		"title": "Weighbridge",
		"route": "/desk/gate-and-weighbridge/gate-entry",
	}
]

app_include_js = ["/assets/rjc_agros/js/rjc_gate.js?v=7"]

after_install = "rjc_agros.setup.install.after_install"
after_migrate = "rjc_agros.setup.install.after_migrate"

# Gate Entry -> Weighbridge Ticket -> Inward Quality Check -> receipt / bill
_gate = {
	"validate": "rjc_agros.flow.on_document_validate",
	"on_submit": "rjc_agros.flow.on_document_submit",
	"on_cancel": "rjc_agros.flow.on_document_cancel",
	"on_update": "rjc_agros.flow.on_document_update",
	"after_delete": "rjc_agros.flow.on_document_delete",
	"before_update_after_submit": "rjc_agros.flow.before_document_update_after_submit",
	"on_update_after_submit": "rjc_agros.flow.on_document_update_after_submit",
}
doc_events = {
	"Purchase Receipt": dict(_gate),
	"Purchase Invoice": dict(_gate),
	"Delivery Note": dict(_gate),
	"Sales Invoice": dict(_gate),
	# the ticket is added and updated by the weighbridge software; we only tie it to its gate entry
	"Weighbridge Ticket": {
		"after_insert": "rjc_agros.flow.ticket_changed",
		"on_update": "rjc_agros.flow.ticket_changed",
		"on_trash": "rjc_agros.flow.ticket_on_trash",
	},
}

# A weighbridge ticket and a gate entry only mirror which quality check, receipt or bill belongs to them.
# Those mirror links must never make the framework offer to delete the ticket or the gate entry together
# with a quality check (or a bill) that is being deleted. flow.py clears the mirror fields itself.
ignore_links_on_delete = ["Weighbridge Ticket", "Gate Entry"]
