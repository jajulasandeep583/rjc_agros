frappe.query_reports["Gate Entry Register"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -30), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "entry_type", label: __("Movement"), fieldtype: "Select", options: "\nInward\nOutward" },
		{ fieldname: "material_category", label: __("Material Category"), fieldtype: "Select", options: "\nBroken Rice\nMaize\nCoal\nRice Husk\nChemicals\nStore Item\nCivil Material\nProject Material\nEthanol\nENA\nDDGS\nWet Cake\nSyrup\nScrap\nAsh\nOther" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nAt Gate\nWeighing\nWeighed\nGate Out\nCancelled" },
		{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
	],
};
