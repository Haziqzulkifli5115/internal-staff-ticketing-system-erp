# ERP integration design

PartsDesk works **with no ERP at all**: the AI answers from the company's approved documents, and questions
that need live data go to the right department. Its main strength is that it **can connect to the ERP a
customer already uses**, so nobody changes systems. ERPNext is the working example tested live in this
project; Odoo, SAP S/4HANA, SAP Business One, Dynamics 365 Business Central, AutoCount, SQL Account, a generic
REST connector and file import are built as well and can be chosen on the admin page.

## Rules that hold for every ERP

1. **Optional.** "No ERP" is a normal, supported setting.
2. **Read-only, twice over.** PartsDesk has no code that writes to an ERP, and the login it uses is limited
   to reading by the ERP itself. "Test connection" fails if the login can change data.
3. **Through the ERP's API, never its database.** Reading SAP HANA, SQL Server or MariaDB tables directly
   would skip the ERP's own permissions, break on upgrades and usually breach the licence.
4. **Same access rules.** Prices only for Procurement/Finance reps and heads and management, part costs only
   for Finance and management, whatever ERP the figures come from (app/erp/tools.py).
5. **Fails safe.** If the ERP is down, slow or misconfigured, the ticket goes to people. It never blocks.
6. **Secrets protected.** The ERP password is stored encrypted with `ERP_SECRET_KEY` (not in the database),
   is never sent back to the browser, and every change and test is in the audit log.

## How it is built

```
agent (app/tickets/agent.py)
  │  asks only for lookups the connected ERP supports
  ▼
lookups + access rules (app/erp/tools.py)
  │  common format (app/erp/models.py): Item, StockLine, PurchaseOrder, WorkOrder, Bom, Price, SalesOrder
  ▼
registry (app/erp/registry.py): which ERP is in use
  ├── NoErp                 app/erp/base.py       capabilities: none
  ├── ERPNextAdapter        app/erp/erpnext.py    capabilities: all seven lookups
  ├── OdooAdapter, SapS4Adapter, SapB1Adapter, DynamicsBCAdapter, AutoCountAdapter,
  │   SqlAccountAdapter, GenericRestAdapter, FileImportAdapter   app/erp/<name>.py
  └── shared HTTP plumbing (timeouts, retry, cache, errors)      app/erp/http.py
```

| Lookup | Common format | ERPNext source (built) |
|---|---|---|
| stock | `StockLine(warehouse, on_hand, reserved, on_order)` | `Bin` |
| purchase_orders | `PurchaseOrder(number, supplier, due_on, status, received_pct, lines)` | `Purchase Order` |
| work_orders | `WorkOrder(number, item_code, qty, start_on, status, materials)` | `Work Order` (required items) |
| bom, part_cost | `Bom(number, item_code, lines, material_cost)` | default `BOM` |
| item_prices | `Price(price_list, amount, currency, supplier)` | `Item Price` |
| sales_orders | `SalesOrder(number, customer, deliver_by, status, lines)` | `Sales Order` |

**Choosing the ERP:** the admin opens *ERP connection* in the web app, picks the ERP, fills in the fields
that ERP needs (address, database, tenant, keys …), presses *Test connection*, then *Save and use* (`/admin/erp`, table `erp_connection`,
migration 010). Until something is saved there, `ERP_PROVIDER` and `ERP_*` in `.env` are used.
`ERP_PROVIDER=fake` (tests) always wins and never touches a real ERP.

**Capabilities:** each adapter lists the lookups its ERP can answer. The AI is only offered those, and if a
question needs one that is missing, the ticket goes to people with the reason "needs live ERP data that is
not connected". A small accounting package without manufacturing simply has no `work_orders` or `bom`.

## Adding an ERP: checklist

1. Write `app/erp/<name>.py` with a class based on `ErpAdapter`: set `provider`, `label`, `capabilities`,
   and translate each supported lookup into the common format.
2. Escape item codes and numbers for the ERP's query language (for OData, `'` becomes `''`). They are
   already limited to letters, digits and `. _ / -` by `clean_code`.
3. `test_connection()`: log in, read one record, and check the login **cannot** write.
4. Timeouts (3 s connect, 8 s read), one retry, Redis cache, raise `ERPUnavailable` on failure.
5. Add a `from_settings(values, secrets)` function, and an entry in `PROVIDERS` (app/erp/registry.py) with
   its fields; fields of kind `secret` are stored encrypted.
6. Tests with recorded replies in that ERP's format (tests/test_erp_adapters.py), then one round of checks
   against a real system before a customer relies on it.

## The ERPs PartsDesk connects to

All of them can be chosen on the admin page. ERPNext is the example used and **tested live** in this project.
The others are **built from each vendor's API documentation and tested with recorded replies** in that
ERP's format (tests/test_erp_adapters.py). Before relying on one, press *Test connection* with the customer's
system once, because each installation can differ (versions, add-ons, permissions).

| ERP | Stock | Purchase orders | Work orders | BOM | Prices | Part cost | Sales orders |
|---|---|---|---|---|---|---|---|
| ERPNext | yes | yes | yes | yes | yes | yes | yes |
| Odoo | yes | yes | yes (Manufacturing app) | yes | yes | yes | yes |
| SAP S/4HANA | yes | yes | yes | yes | yes (info records) | no | yes |
| SAP Business One | yes | yes | yes | yes | yes | yes | yes |
| Dynamics 365 Business Central | yes (total) | yes | no | no | yes | no | yes |
| AutoCount (AOTG) | if path set | if path set | no | no | yes | no | if path set |
| SQL Account | if the reply has a balance | no | no | no | yes | no | no |
| Generic REST | as mapped | as mapped | no | no | as mapped | no | as mapped |
| File import | if file | if file | if file | if file | if file | if BOM file | if file |

"no" means the ERP's standard API does not offer it. Those questions go to people, with the reason given.

### What each needs (the fields on the admin page)

| ERP | Settings | Where the customer gets them |
|---|---|---|
| ERPNext | address, API key, API secret | User › API Access › Generate Keys, for a user with a read-only role |
| Odoo | address, database (if several), API key, currency | Preferences › Account Security › New API key, for a user whose groups only read |
| SAP S/4HANA | Gateway address, SAP client, user, password, plant (optional) | Communication user + arrangement (cloud) or technical user (on-premise), display authorisations for the APIs listed above |
| SAP Business One | Service Layer address (port 50000), company database, B1 user, password, self-signed certificate yes/no | A B1 user with read-only authorisations |
| Dynamics 365 BC | tenant ID, environment, company name, client ID, client secret, currency | Microsoft Entra app registration (client credentials), registered in BC under Microsoft Entra Applications with D365 READ |
| AutoCount | AOTG address, user, password, account book API key, paths | Book activated with AOTG; paths copied from the installation's AOTG API reference |
| SQL Account | API address, access key, secret key (region and service have defaults) | Tools › Maintain User › More › API Secret Key, for an API user with view rights |
| Generic REST | API address, login header and value, mapping (JSON) | The ERP's API documentation; mapping format in app/erp/generic_rest.py |
| File import | maximum age of the data | The ERP exports CSV files into ERP_IMPORT_DIR (formats in app/erp/file_import.py) |

### How each one talks to its ERP

- **Odoo:** `POST /json/2/<model>/search_read` with `Authorization: bearer <key>` (and `X-Odoo-Database`).
  Models: product.product, stock.quant, purchase.order(.line), mrp.production with stock.move, mrp.bom(.line),
  product.supplierinfo, sale.order(.line). *Test connection* asks Odoo `has_access("write")` and fails if the
  key can change products. Older XML-RPC/JSON-RPC is deprecated, so it is not used. On Odoo's own cloud, API
  access needs a Custom plan.
- **SAP S/4HANA:** OData V2 under `/sap/opu/odata/sap/` with Basic authentication and `sap-client`:
  API_PRODUCT_SRV, API_MATERIAL_STOCK_SRV (unrestricted stock), API_PURCHASEORDER_PROCESS_SRV (with schedule
  lines for due dates and receipts), API_PRODUCTION_ORDER_2_SRV (components), API_BILL_OF_MATERIAL_SRV;v=0002,
  API_INFORECORD_PROCESS_SRV, API_SALES_ORDER_SRV. Numeric material numbers are tried as typed and with leading
  zeros. Values in `$filter` are quoted and escaped.
- **SAP Business One:** Service Layer `/b1s/v2`: Login (session cookie, logs in again when it expires), Items
  with warehouse info and prices, PurchaseOrders and Orders (filtered with `DocumentLines/any(...)`, with a
  fallback for Service Layers that refuse it), ProductionOrders, ProductTrees, PriceLists.
- **Dynamics 365 Business Central:** Microsoft sign-in (client credentials) then API v2.0: companies, items,
  purchaseOrders with purchaseOrderLines, salesOrders with salesOrderLines.
- **AutoCount:** AOTG login `POST /api/public/v1/TokenAuth/Authenticate` with user, password and the book's API
  key; the token goes in the `SOTC_AUTH` header. The read paths differ per installation and are settings.
  Orders are read by item through the configured paths; AOTG has no lookup by order number.
- **SQL Account:** `https://api.sql.my` with AWS Signature V4 (ap-southeast-1, execute-api), checked against
  the official AWS test case. `/stockitem` gives the item, reference cost and price, and prices per unit of
  measure. If the reply has no stock balance, stock questions go to people instead of saying "0 in stock".
- **Generic REST:** any JSON API, described by a mapping. Paths must start with `/` and stay on the given address.
- **File import:** CSV files in ERP_IMPORT_DIR. Every answer says how old the data is, and data older than the
  limit counts as unavailable. `python scripts/export_erp_csv.py` writes the mock data in this format.

### Bridge agent (designed, for ERPs that only exist inside the office network)
A small program installed on a PC or server next to the ERP. It connects **out** to PartsDesk over HTTPS,
so the customer's IT does not open any port. PartsDesk sends it signed lookup requests from the fixed list
above. It runs them against the local ERP with its read-only login and sends back the common format.
It refuses anything that is not on the list. Until it exists, file import covers these ERPs.
