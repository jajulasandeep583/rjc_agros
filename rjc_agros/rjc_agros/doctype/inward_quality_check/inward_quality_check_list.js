frappe.listview_settings["Inward Quality Check"] = {
	add_fields: ["result"],
	get_indicator(doc) {
		const color = { Accepted: "green", "Accepted with Deduction": "orange", "Accepted with Deviation": "yellow", Rejected: "red" }[doc.result] || "gray";
		return [__(doc.result), color, "result,=," + doc.result];
	},
};
