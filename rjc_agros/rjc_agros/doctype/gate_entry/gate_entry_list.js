frappe.listview_settings["Gate Entry"] = {
	add_fields: ["status", "quality_result"],
	get_indicator(doc) {
		const color = { "At Gate": "orange", Weighing: "yellow", Weighed: "blue", "Gate Out": "green", Cancelled: "gray" }[doc.status] || "gray";
		return [__(doc.status), color, "status,=," + doc.status];
	},
};
