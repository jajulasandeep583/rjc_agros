from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from rjc_agros.setup import gate
from rjc_agros.setup.custom_fields import get_custom_fields


def after_install():
	create_custom_fields(get_custom_fields(), update=True)
	gate.run_all()


def after_migrate():
	create_custom_fields(get_custom_fields(), update=True)
	gate.run_all()
