frappe.query_reports["Weighbridge Register"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -30), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "direction", label: __("Direction"), fieldtype: "Select", options: "\nInward\nOutward" },
		{ fieldname: "ticket_status", label: __("Ticket Status"), fieldtype: "Select", options: "\nOpen\nCompleted" },
		{ fieldname: "vehicle_no", label: __("Vehicle No"), fieldtype: "Data" },
		{ fieldname: "party", label: __("Party"), fieldtype: "Data" },
		{ fieldname: "material", label: __("Material"), fieldtype: "Data" },
		{ fieldname: "pending", label: __("Pending"), fieldtype: "Select", options: "\nNo Gate Entry\nNo Quality Check\nNot Billed" },
	],
};
