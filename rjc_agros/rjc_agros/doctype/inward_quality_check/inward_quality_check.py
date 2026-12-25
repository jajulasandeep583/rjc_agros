import frappe
from frappe.model.document import Document

from rjc_agros import flow


class InwardQualityCheck(Document):
	def validate(self):
		flow.quality_validate(self)

	def on_update(self):
		flow.refresh_gate_entry(self.gate_entry)

	def on_trash(self):
		flow.quality_on_trash(self)

	def after_delete(self):
		flow.refresh_gate_entry(self.gate_entry)
