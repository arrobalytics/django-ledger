"""
Characterization tests for the page title on the customer estimate detail and update pages.

EstimateModelDetailView and EstimateModelUpdateView put the view's PAGE_TITLE in the template context as page_title.
The value is the translated title itself, a string, not a tuple, and matches header_title.
"""

from django.http import HttpResponse

from django_ledger.models import EstimateModel
from django_ledger.tests.test_views.base import DjangoLedgerViewTestCase
from django_ledger.views.estimate import EstimateModelDetailView, EstimateModelUpdateView

DETAIL_URL_NAME: str = 'customer-estimate-detail'
UPDATE_URL_NAME: str = 'customer-estimate-update'


class EstimatePageTitleTest(DjangoLedgerViewTestCase):
    """
    Pins page_title on the estimate detail and update pages.
    """

    def get_draft_estimate(self) -> EstimateModel:
        """
        Returns the first draft estimate of the test entity, ordered by UUID so the choice is stable.
        """
        estimate_model = (
            EstimateModel.objects.filter(entity=self.get_entity(), status=EstimateModel.CONTRACT_STATUS_DRAFT)
            .order_by('uuid')
            .first()
        )
        self.assertIsNotNone(estimate_model, 'Fixture must include at least one draft estimate')
        return estimate_model

    def get_estimate_page(self, url_name: str) -> HttpResponse:
        """
        Logs in as the owner and returns the named estimate page for a draft estimate.
        """
        estimate_model = self.get_draft_estimate()
        return self.assert_get_ok(self.reverse_entity(url_name, ce_pk=estimate_model.uuid))

    def assert_page_title(self, response: HttpResponse, expected_title: str) -> None:
        """
        Checks that page_title is the expected title, as a single string value equal to header_title.
        """
        page_title = response.context['page_title']
        self.assertNotIsInstance(page_title, (tuple, list))
        self.assertEqual(str(page_title), str(expected_title))
        self.assertEqual(str(page_title), str(response.context['header_title']))

    def test_detail_page_title_is_the_view_title(self) -> None:
        """
        The detail page shows the detail view's PAGE_TITLE as its page title.
        """
        response = self.get_estimate_page(DETAIL_URL_NAME)
        self.assert_page_title(response, EstimateModelDetailView.PAGE_TITLE)

    def test_update_page_title_is_the_view_title(self) -> None:
        """
        The update page shows the update view's PAGE_TITLE as its page title.
        """
        response = self.get_estimate_page(UPDATE_URL_NAME)
        self.assert_page_title(response, EstimateModelUpdateView.PAGE_TITLE)
