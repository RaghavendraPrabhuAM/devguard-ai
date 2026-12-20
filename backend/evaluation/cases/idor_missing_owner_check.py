from flask import jsonify

from .models import Invoice


def get_invoice(invoice_id):
    # Any signed-in user can read any invoice: no check that it belongs to them.
    invoice = Invoice.query.get(invoice_id)
    return jsonify(invoice.to_dict())
