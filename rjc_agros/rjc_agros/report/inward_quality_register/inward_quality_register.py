from rjc_agros import plant_reports


def execute(filters=None):
	return plant_reports.run('Inward Quality Register', filters or {})
