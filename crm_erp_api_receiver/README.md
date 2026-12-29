# ERP CRM/PMS Integration — Odoo 19 (Change 3 revised)

- Incoming CRM/PMS `/api/v1/customers/upsert` remains unchanged (Changes 1 and 2).
- ERP scheduled action `ERP Existing Customer Codes to CRM/PMS` generates missing customer codes on ERP company records and sends the code, ERP edits and new contacts to CRM/PMS (see Two-way sync).
- ERP receiver URL: `http://127.0.0.1:8019/api/v1/erp/customer-code/sync` (replace port where applicable).
- CRM/PMS does **not** create new companies through this scheduled action.
- ERP sync states: pending, success, not_found, failed. Pending edits processed first; failed/not_found are retried in rotating batches. Success records skipped.
- Configure outbound URL and receiver Bearer token under Settings.

## Two-way sync (19.0.1.3.0)

- ERP edits of a linked customer are sent to CRM/PMS by the same scheduled action (every 5 minutes).
- Company: name, website, email, phone, mobile, GST/Tax ID, street, street2, city, ZIP, state, country. Contact: name, email, phone, mobile, job position. Fields that exist on one side only are never sent.
- Same field edited on both sides before a sync: the CRM/PMS value is kept. Clearing a field is not synced.
- Values CRM/PMS refuses are listed in the customer's chatter. ERP never creates a company in CRM/PMS.
