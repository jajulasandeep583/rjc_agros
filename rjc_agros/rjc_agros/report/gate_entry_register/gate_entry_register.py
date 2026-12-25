from rjc_agros import plant_reports


def execute(filters=None):
	return plant_reports.run('Gate Entry Register', filters or {})
