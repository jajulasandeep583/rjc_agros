## RJC Agros

Customisations for **RJC AGROS LIMITED** on ERPNext v16.

### What it adds

Read-only fields that link every record migrated from Tally (company 010068, books 1 April 2011 to 21 October 2026) back to its Tally original:

| DocType | Fields |
| --- | --- |
| Journal Entry, Purchase Invoice, Payment Entry | Tally Voucher Type, Tally Voucher No, Tally Reference, Tally GUID (unique) |
| Supplier, Customer | Tally Ledger, Tally Group |
| Account | Tally Name |

The fields are created on install and re-applied on every `bench migrate` (`rjc_agros/setup/custom_fields.py`). They are empty on new transactions.

### Requirements

- Frappe 16, ERPNext 16, India Compliance 16 (HRMS 16 is also installed on the RJC site)

### Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/jajulasandeep583/rjc_agros --branch version-16
bench --site <site> install-app rjc_agros
```

To restore the RJC site backup, install erpnext, hrms, india_compliance and rjc_agros on the new site first, then restore the database and files.

### License

mit

## Gate Entry, Weighbridge and Inward Quality (added December 2026)

Flow: **Gate Entry** (security) -> **Weighbridge Ticket** (sent by the weighbridge software) -> **Inward Quality Check** (lab)
-> Purchase Receipt / Purchase Invoice (or Delivery Note / Sales Invoice for outward) -> Gate Out.

What the app adds:

- DocTypes `Gate Entry`, `Inward Quality Check` (+ child `Inward Quality Reading`).
- Link fields named `rjc_*` on Purchase Receipt, Purchase Invoice, Delivery Note and Sales Invoice: gate entry, weighbridge ticket,
  gross / tare / net weight, quality check and result.
- Link fields named `rjc_*` at the end of the site's own `Weighbridge Ticket` doctype (gate entry, quality check, receipt, bill).
  Nothing the weighbridge software sends is changed; the ticket is tied to its gate entry by vehicle number.
- Reports: Gate Entry Register, Weighbridge Ticket Tracking, Inward Quality Register.
- Roles `RJC Security`, `RJC Weighbridge`, `RJC Lab`, a "Gate & Weighbridge" side menu and desk tile.

Quality tests and limits come from the standard **Quality Inspection Template** set on the Item.

What the app never touches on update: print formats, letter heads, other apps' menus, and the "Gate & Weighbridge" menu once it exists
(it is created once and then belongs to the site). Setup code is in `rjc_agros/setup/gate.py` and only adds what is missing.
