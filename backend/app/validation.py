"""Check extracted invoice data for mistakes before a person relies on it."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.extraction import Invoice

# Printed invoices round to the cent, so allow a one-cent difference.
TOLERANCE = Decimal("0.01")

REQUIRED_FIELDS = ("supplier", "invoice_number", "date", "total")


class Issue(BaseModel):
    field: str
    message: str


def to_decimal(value: float) -> Decimal:
    # Going through str() avoids float noise such as 0.1 + 0.2.
    return Decimal(str(value))


def differs(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) > TOLERANCE


def check_required_fields(invoice: Invoice) -> list[Issue]:
    return [
        Issue(field=name, message=f"{name} is missing.")
        for name in REQUIRED_FIELDS
        if getattr(invoice, name) in (None, "")
    ]


def check_date(invoice: Invoice) -> list[Issue]:
    if not invoice.date:
        return []  # Already reported as missing.
    try:
        parsed = date.fromisoformat(invoice.date)
    except ValueError:
        return [Issue(field="date", message=f"'{invoice.date}' is not a valid date.")]
    if parsed > date.today():
        return [Issue(field="date", message="Invoice date is in the future.")]
    return []


def check_negative_amounts(invoice: Invoice) -> list[Issue]:
    amounts = {"subtotal": invoice.subtotal, "tax": invoice.tax, "total": invoice.total}
    return [
        Issue(field=name, message=f"{name} is negative.")
        for name, value in amounts.items()
        if value is not None and value < 0
    ]


def check_line_items(invoice: Invoice) -> list[Issue]:
    issues = []
    for number, item in enumerate(invoice.items, start=1):
        field = f"items[{number}]"
        if item.amount is None:
            issues.append(Issue(field=field, message="Item amount is missing."))
        elif item.quantity is not None and item.unit_price is not None:
            expected = to_decimal(item.quantity) * to_decimal(item.unit_price)
            if differs(expected, to_decimal(item.amount)):
                issues.append(
                    Issue(
                        field=field,
                        message=f"Quantity x unit price is {expected}, but amount is {item.amount}.",
                    )
                )
    return issues


def check_subtotal(invoice: Invoice) -> list[Issue]:
    # Skip if any amount is unreadable, since the sum would be wrong anyway.
    if invoice.subtotal is None or not invoice.items:
        return []
    if any(item.amount is None for item in invoice.items):
        return []
    items_sum = sum(to_decimal(item.amount) for item in invoice.items)
    if differs(items_sum, to_decimal(invoice.subtotal)):
        return [
            Issue(
                field="subtotal",
                message=f"Items add up to {items_sum}, but subtotal is {invoice.subtotal}.",
            )
        ]
    return []


def check_total(invoice: Invoice) -> list[Issue]:
    if invoice.subtotal is None or invoice.tax is None or invoice.total is None:
        return []
    expected = to_decimal(invoice.subtotal) + to_decimal(invoice.tax)
    if differs(expected, to_decimal(invoice.total)):
        return [
            Issue(
                field="total",
                message=f"Subtotal plus tax is {expected}, but total is {invoice.total}.",
            )
        ]
    return []


def check_invoice(invoice: Invoice) -> list[Issue]:
    """Return every problem found. An empty list means no problems were detected."""
    return [
        *check_required_fields(invoice),
        *check_date(invoice),
        *check_negative_amounts(invoice),
        *check_line_items(invoice),
        *check_subtotal(invoice),
        *check_total(invoice),
    ]
