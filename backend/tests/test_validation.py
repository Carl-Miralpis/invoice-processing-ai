from app.extraction import Invoice, LineItem
from app.validation import check_invoice

# A correct invoice. Each test changes one thing and checks the result.
GOOD = Invoice(
    supplier="ABC Office Supplies",
    invoice_number="INV-001",
    date="2026-12-10",
    currency="PHP",
    items=[
        LineItem(description="Bond paper", quantity=5, unit_price=250.00, amount=1250.00),
        LineItem(description="Ballpens", quantity=10, unit_price=12.00, amount=120.00),
    ],
    subtotal=1370.00,
    tax=164.40,
    total=1534.40,
)


def fields(invoice: Invoice) -> list[str]:
    return [issue.field for issue in check_invoice(invoice)]


def test_correct_invoice_has_no_issues():
    assert check_invoice(GOOD) == []


def test_flags_missing_supplier():
    assert fields(GOOD.model_copy(update={"supplier": None})) == ["supplier"]


def test_flags_invalid_date():
    assert fields(GOOD.model_copy(update={"date": "10/12/2026"})) == ["date"]


def test_flags_future_date():
    assert fields(GOOD.model_copy(update={"date": "2999-01-01"})) == ["date"]


def test_flags_negative_total():
    # Both checks fire: the negative amount and the total no longer adding up.
    assert "total" in fields(GOOD.model_copy(update={"total": -1534.40}))


def test_flags_wrong_line_amount():
    bad_item = LineItem(description="Bond paper", quantity=5, unit_price=250.00, amount=1000.00)
    invoice = GOOD.model_copy(update={"items": [bad_item, GOOD.items[1]]})

    assert "items[1]" in fields(invoice)


def test_flags_items_that_do_not_match_subtotal():
    assert fields(GOOD.model_copy(update={"subtotal": 2000.00})) == ["subtotal", "total"]


def test_flags_total_that_does_not_match_subtotal_plus_tax():
    assert fields(GOOD.model_copy(update={"total": 1600.00})) == ["total"]


def test_allows_one_cent_rounding_difference():
    assert check_invoice(GOOD.model_copy(update={"total": 1534.41})) == []


def test_flags_missing_item_amount():
    item = LineItem(description="Ballpens", quantity=10, unit_price=12.00, amount=None)
    invoice = GOOD.model_copy(update={"items": [GOOD.items[0], item]})

    # The subtotal check is skipped, because the sum can't be trusted.
    assert fields(invoice) == ["items[2]"]
