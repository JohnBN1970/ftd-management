"""Financial dependencies for complete documents and derived per-person margins."""
LABELS = {
    'ftd_buy_view': 'Opslagtarief in margeoverzicht bekijken',
    'revenue_view': 'Omzet bekijken',
    'cost_view': 'Kosten bekijken',
    'supplier_margin_view': 'Leveranciersmarge bekijken',
    'ftd_margin_view': 'FTD-marge bekijken',
    'total_margin_view': 'Totale marge bekijken',
    'totals_view': 'Financiële totalen bekijken',
}
RATE_FIELDS = {
    'original_cost_cents': ('inkoop_view',),
    'ftd_buy_cents': ('ftd_buy_view','verkoop_view'),
    'legacy_ftd_buy_cents': ('ftd_buy_view','verkoop_view'),
    'customer_sell_cents': ('customer_sell_view',),
    'supplier_margin_cents': ('supplier_margin_view','inkoop_view','ftd_buy_view','verkoop_view'),
    'ftd_margin_cents': ('ftd_margin_view','ftd_buy_view','verkoop_view','customer_sell_view'),
    'total_margin_cents': ('total_margin_view','inkoop_view','customer_sell_view'),
}
# Amounts and hours on customer documents also reveal the selling rate.
DOCUMENT_ROUTES = {
    'invoice_list','invoice_document','invoice_issue','manual_invoice_issue',
    'invoice_drafts_list','invoice_drafts_save','invoice_hours_drafts_sync','invoice_hours_preview','billing_invoice_issue',
    'billing_contracts_read','billing_contracts_write','billing_change_create',
    'billing_milestone_reserve','billing_change_reserve','finance_dashboard',
    'finance_ledger','finance_payment','invoice_work_queue',
}


def safe_rates(rows, rights):
    return [{key: value for key, value in row.items()
             if key in ('name','person') or
             (key in RATE_FIELDS and all(rights[perm] for perm in RATE_FIELDS[key]))}
            for row in rows]
