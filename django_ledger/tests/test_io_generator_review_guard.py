"""
Characterization tests for when EntityDataGenerator moves a generated bill or purchase order into review.

EntityDataGenerator.create_bill and create_po draw one random number after the document and its items are saved. The
document goes to review only when that draw is above 0.25 and the document has a non-zero amount. Zero-amount bills and
purchase orders stay in draft. The draw is always taken, even for zero-amount documents, so a seeded run produces the
same sequence of random numbers either way.

The generator's collaborators are replaced with mocks and its random helpers are patched, so these tests need neither
a database nor Faker.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase

from django_ledger.io import io_generator
from django_ledger.io.io_generator import EntityDataGenerator

DRAFT_DATE: date = date(2026, 1, 15)
NON_ZERO_AMOUNT: Decimal = Decimal('125.50')
ZERO_AMOUNT: Decimal = Decimal('0.00')

DRAW_BELOW_THRESHOLD: float = 0.10
DRAW_AT_THRESHOLD: float = 0.25
DRAW_ABOVE_THRESHOLD: float = 0.26
DRAW_HIGH: float = 0.90

# One line item per document. Each item takes three draws (quantity, unit cost, entity unit) before the review draw.
DRAWS_BEFORE_REVIEW_GUARD: int = 3

BILL_AMOUNT_FIELD: str = 'amount_due'
PO_AMOUNT_FIELD: str = 'po_amount'

GENERATOR_COLLABORATORS: tuple[str, ...] = (
    'vendor_models',
    'accounts_by_role',
    'expense_models',
    'product_models',
    'entity_unit_models',
    'logger',
    'user_model',
)


class ReviewGuardRun:
    """
    The outcome of one patched create_bill or create_po call: the document mock and how many random draws were taken.
    """

    def __init__(self, document: mock.MagicMock, draw_count: int) -> None:
        self.document = document
        self.draw_count = draw_count

    @property
    def moved_to_review(self) -> bool:
        """
        True when the generator called mark_as_review on the document.
        """
        return self.document.mark_as_review.called


class GeneratorReviewGuardMixIn:
    """
    Runs EntityDataGenerator.create_bill or create_po against mocks, with every random draw returning a fixed value.
    """

    def make_generator(self, document: mock.MagicMock) -> EntityDataGenerator:
        """
        Returns a generator whose entity hands back the given document for both bills and purchase orders.
        """
        generator = EntityDataGenerator.__new__(EntityDataGenerator)
        generator.entity_model = mock.MagicMock()
        generator.entity_model.create_bill.return_value = document
        generator.entity_model.create_purchase_order.return_value = document
        for attribute_name in GENERATOR_COLLABORATORS:
            setattr(generator, attribute_name, mock.MagicMock())
        generator.get_next_timestamp = mock.MagicMock()
        return generator

    def run_generator(self, method_name: str, amount_field: str, amount: Decimal | None, draw: float) -> ReviewGuardRun:
        """
        Calls the named generator method for a document with the given amount, and counts the random draws it takes.
        """
        document = mock.MagicMock()
        setattr(document, amount_field, amount)
        generator = self.make_generator(document)
        draws: list[float] = []

        def fixed_random() -> float:
            draws.append(draw)
            return draw

        def lowest_randint(low: int, high: int) -> int:
            return low

        def any_choice(options: object) -> mock.MagicMock:
            return mock.MagicMock()

        with (
            mock.patch.object(io_generator, 'random', fixed_random),
            mock.patch.object(io_generator, 'randint', lowest_randint),
            mock.patch.object(io_generator, 'choice', any_choice),
            mock.patch.object(io_generator, 'ItemTransactionModel', mock.MagicMock()),
        ):
            method: Callable[..., None] = getattr(generator, method_name)
            method(date_draft=DRAFT_DATE)
        return ReviewGuardRun(document=document, draw_count=len(draws))


class BillReviewGuardTest(GeneratorReviewGuardMixIn, SimpleTestCase):
    """
    Pins when create_bill moves a generated bill from draft to review.
    """

    def run_bill(self, amount: Decimal | None, draw: float) -> ReviewGuardRun:
        """
        Runs create_bill for a bill with the given amount due, with every draw returning the given value.
        """
        return self.run_generator('create_bill', BILL_AMOUNT_FIELD, amount, draw)

    def test_bill_with_amount_moves_to_review_when_draw_passes(self) -> None:
        """
        A bill with an amount due goes to review when the draw is above 0.25.
        """
        self.assertTrue(self.run_bill(NON_ZERO_AMOUNT, DRAW_ABOVE_THRESHOLD).moved_to_review)
        self.assertTrue(self.run_bill(NON_ZERO_AMOUNT, DRAW_HIGH).moved_to_review)

    def test_bill_stays_in_draft_when_draw_fails(self) -> None:
        """
        A draw of 0.25 or less leaves the bill in draft. The comparison is strict.
        """
        self.assertFalse(self.run_bill(NON_ZERO_AMOUNT, DRAW_BELOW_THRESHOLD).moved_to_review)
        self.assertFalse(self.run_bill(NON_ZERO_AMOUNT, DRAW_AT_THRESHOLD).moved_to_review)

    def test_bill_with_no_amount_stays_in_draft(self) -> None:
        """
        A bill with a zero or missing amount due stays in draft even when the draw passes.
        """
        for amount in (ZERO_AMOUNT, None):
            with self.subTest(amount=amount):
                self.assertFalse(self.run_bill(amount, DRAW_HIGH).moved_to_review)

    def test_bill_review_draw_is_taken_even_with_no_amount(self) -> None:
        """
        The review draw happens before the amount is checked, so a zero-amount bill uses up the same draw.
        """
        zero_run = self.run_bill(ZERO_AMOUNT, DRAW_HIGH)
        self.assertEqual(zero_run.draw_count, DRAWS_BEFORE_REVIEW_GUARD + 1)
        self.assertEqual(
            self.run_bill(NON_ZERO_AMOUNT, DRAW_BELOW_THRESHOLD).draw_count,
            self.run_bill(ZERO_AMOUNT, DRAW_BELOW_THRESHOLD).draw_count,
        )


class PurchaseOrderReviewGuardTest(GeneratorReviewGuardMixIn, SimpleTestCase):
    """
    Pins when create_po moves a generated purchase order from draft to review.
    """

    def run_po(self, amount: Decimal | None, draw: float) -> ReviewGuardRun:
        """
        Runs create_po for a purchase order with the given amount, with every draw returning the given value.
        """
        return self.run_generator('create_po', PO_AMOUNT_FIELD, amount, draw)

    def test_po_with_amount_moves_to_review_when_draw_passes(self) -> None:
        """
        A purchase order with an amount goes to review when the draw is above 0.25.
        """
        self.assertTrue(self.run_po(NON_ZERO_AMOUNT, DRAW_ABOVE_THRESHOLD).moved_to_review)
        self.assertTrue(self.run_po(NON_ZERO_AMOUNT, DRAW_HIGH).moved_to_review)

    def test_po_stays_in_draft_when_draw_fails(self) -> None:
        """
        A draw of 0.25 or less leaves the purchase order in draft. The comparison is strict.
        """
        self.assertFalse(self.run_po(NON_ZERO_AMOUNT, DRAW_BELOW_THRESHOLD).moved_to_review)
        self.assertFalse(self.run_po(NON_ZERO_AMOUNT, DRAW_AT_THRESHOLD).moved_to_review)

    def test_po_with_no_amount_stays_in_draft(self) -> None:
        """
        A purchase order with a zero or missing amount stays in draft even when the draw passes.
        """
        for amount in (ZERO_AMOUNT, None):
            with self.subTest(amount=amount):
                self.assertFalse(self.run_po(amount, DRAW_HIGH).moved_to_review)

    def test_po_review_draw_is_taken_even_with_no_amount(self) -> None:
        """
        The review draw happens before the amount is checked, so a zero-amount purchase order uses up the same draw.
        """
        self.assertEqual(self.run_po(ZERO_AMOUNT, DRAW_HIGH).draw_count, DRAWS_BEFORE_REVIEW_GUARD + 1)
        self.assertEqual(
            self.run_po(NON_ZERO_AMOUNT, DRAW_BELOW_THRESHOLD).draw_count,
            self.run_po(ZERO_AMOUNT, DRAW_BELOW_THRESHOLD).draw_count,
        )
