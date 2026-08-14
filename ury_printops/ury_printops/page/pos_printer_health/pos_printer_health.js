frappe.pages["pos-printer-health"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("POS Printer Health Dashboard"),
		single_column: true,
	});

	new PrinterHealthDashboard(wrapper);
};

class PrinterHealthDashboard {
	constructor(wrapper) {
		this.wrapper = $(wrapper);
		this.page = wrapper.page;
		this.setup_container();
		this.refresh();
		this.setup_realtime();
	}

	setup_container() {
		this.page.main.empty();
		this.container = $(frappe.render_template("pos_printer_health", {})).appendTo(
			this.page.main
		);
	}

	refresh() {
		frappe.call({
			method: "ury_printops.api.health_ui.get_all_printer_health",
			callback: (r) => {
				this.render(r.message || []);
			},
		});
	}

	render(data) {
		this.container.empty();

		if (!data.length) {
			this.container.html(
				`<div class="alert alert-info">${__("No printer health data available yet.")}</div>`
			);
			return;
		}

		const table = $(
			`<table class="table table-bordered">
				<thead>
					<tr>
						<th>${__("Printer Key")}</th>
						<th>${__("Status")}</th>
						<th>${__("Accepting Jobs")}</th>
						<th>${__("State Reasons")}</th>
						<th>${__("Last Checked")}</th>
					</tr>
				</thead>
				<tbody></tbody>
			</table>`
		);

		const tbody = table.find("tbody");
		data.forEach((row) => {
			const status_class =
				row.status === "online"
					? "text-success"
					: row.status === "offline"
					? "text-danger"
					: "text-muted";

			tbody.append(`
				<tr>
					<td>${frappe.escape_html(row.printer_key)}</td>
					<td class="${status_class}">${__(row.status || "unknown")}</td>
					<td>${row.accepting_jobs ? __("Yes") : __("No")}</td>
					<td>${frappe.escape_html((row.state_reasons || []).join(", "))}</td>
					<td>${frappe.datetime.prettyDate(row.last_checked_at) || "-"}</td>
				</tr>
			`);
		});

		this.container.append(table);
	}

	setup_realtime() {
		frappe.realtime.on("printer_health", () => {
			this.refresh();
		});
	}
}
