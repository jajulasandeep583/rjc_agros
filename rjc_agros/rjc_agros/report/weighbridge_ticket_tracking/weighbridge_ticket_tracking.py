from rjc_agros import plant_reports


def execute(filters=None):
	return plant_reports.run('Weighbridge Ticket Tracking', filters or {})
