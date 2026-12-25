import frappe
from frappe.model.document import Document

from rjc_agros import flow


class GateEntry(Document):
	def validate(self):
		flow.gate_entry_validate(self)

	def on_update(self):
		flow.gate_entry_on_update(self)

	def on_trash(self):
		flow.gate_entry_on_trash(self)

	def after_delete(self):
		flow.gate_entry_after_delete(self)
