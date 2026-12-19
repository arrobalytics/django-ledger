"""
Data-import view integration tests.

DataImportViewTests uses the shared view test base (Faker-seeded data) for login and cross-entity checks.
DataImportRouteContractTest pins every data-import URL name to its path, so links and reverse() calls keep working
when the views behind them change. DataImportListLinkTest checks that the import-job list page links to the
data-import-ofx URL. OFXImportStubTest covers the commercial notice page that data-import-ofx serves. The last three
run without Faker.
"""

from __future__ import annotations

from html.parser import HTMLParser
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import resolve, reverse

from django_ledger.models import EntityModel
from django_ledger.settings import DEFAULT_COMMERCIAL_UPGRADE_URL
from django_ledger.tests.test_views.base import DjangoLedgerViewTestCase
from django_ledger.views.data_import import OFXImportCommercialView

ENTITY_SLUG: str = 'acme-co'
JOB_PK: UUID = UUID(int=1)
STAGED_TX_PK: UUID = UUID(int=2)
JOB_PATH: str = f'/data-import/{ENTITY_SLUG}/jobs/{JOB_PK}'
STAGED_TX_PATH: str = f'{JOB_PATH}/txs/{STAGED_TX_PK}'

ROUTES: tuple[tuple[str, dict[str, UUID], str], ...] = (
    ('import-job-list', {}, f'/data-import/{ENTITY_SLUG}/jobs/'),
    ('import-job-detail', {'job_pk': JOB_PK}, f'{JOB_PATH}/detail/'),
    ('import-job-update', {'job_pk': JOB_PK}, f'{JOB_PATH}/update/'),
    ('import-job-delete', {'job_pk': JOB_PK}, f'{JOB_PATH}/delete/'),
    ('data-import-ofx', {}, f'/data-import/{ENTITY_SLUG}/import-ofx/'),
    ('data-import-job-txs-undo', {'job_pk': JOB_PK}, f'{JOB_PATH}/reset/'),
    ('data-import-staged-tx-update', {'job_pk': JOB_PK, 'staged_tx_pk': STAGED_TX_PK}, f'{STAGED_TX_PATH}/update/'),
    ('data-import-staged-tx-undo', {'job_pk': JOB_PK, 'staged_tx_pk': STAGED_TX_PK}, f'{STAGED_TX_PATH}/undo/'),
    ('data-import-staged-tx-unmatch', {'job_pk': JOB_PK, 'staged_tx_pk': STAGED_TX_PK}, f'{STAGED_TX_PATH}/unmatch/'),
)

LINK_USERNAME: str = 'data-import-link-user'
LINK_PASSWORD: str = 'data-import-link-password'
LINK_ENTITY_NAME: str = 'Data Import Link Company'

STUB_ADMIN_USERNAME: str = 'ofx-stub-admin'
STUB_OUTSIDER_USERNAME: str = 'ofx-stub-outsider'
STUB_PASSWORD: str = 'ofx-stub-password'
STUB_ENTITY_NAME: str = 'OFX Stub Company'
STUB_OTHER_ENTITY_NAME: str = 'OFX Stub Other Company'
STUB_TEMPLATE: str = 'django_ledger/data_import/ofx_import_commercial.html'
STUB_MESSAGE: str = 'OFX import is now a commercial feature.'
EXPECTED_DEFAULT_UPGRADE_URL: str = 'https://www.djangoledger.com'
CUSTOM_UPGRADE_URL: str = 'https://example.com/ledger-upgrade'
UPGRADE_LINK_ID: str = 'djl-ofx-import-upgrade-link'


class AnchorCollector(HTMLParser):
    """
    Collects the href of every anchor, the href of each anchor by id, and the tags of any file inputs and forms in an
    HTML document.
    """

    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []
        self.hrefs_by_id: dict[str, str] = {}
        self.file_inputs: int = 0
        self.forms: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """
        Records anchors, file inputs and forms.
        """
        attributes = {name: value or '' for name, value in attrs}
        if tag == 'a' and attributes.get('href'):
            self.hrefs.append(attributes['href'])
            if attributes.get('id'):
                self.hrefs_by_id[attributes['id']] = attributes['href']
        elif tag == 'input' and attributes.get('type', '').lower() == 'file':
            self.file_inputs += 1
        elif tag == 'form':
            self.forms += 1


def collect_anchors(html: str) -> AnchorCollector:
    """
    Parses the HTML and returns the filled collector.
    """
    collector = AnchorCollector()
    collector.feed(html)
    collector.close()
    return collector


class DataImportViewTests(DjangoLedgerViewTestCase):
    def test_import_job_list_login_required(self):
        url = self.reverse_entity('import-job-list')
        self.assert_login_required(url)

    def test_import_job_list_unauthorized_403(self):
        url = self.reverse_foreign('import-job-list')
        self.assert_unauthorized_entity(url)

    def test_import_job_list_200_empty_ok(self):
        url = self.reverse_entity('import-job-list')
        self.assert_get_ok(url)

    def test_data_import_ofx_login_required(self):
        url = self.reverse_entity('data-import-ofx')
        self.assert_login_required(url)

    def test_data_import_ofx_unauthorized_403(self):
        url = self.reverse_foreign('data-import-ofx')
        self.assert_unauthorized_entity(url)

    def test_data_import_ofx_get_200(self):
        url = self.reverse_entity('data-import-ofx')
        self.assert_get_ok(url)


class DataImportRouteContractTest(SimpleTestCase):
    """
    Pins each data-import URL name to the path it reverses to.
    """

    def test_every_route_name_reverses_to_its_path(self) -> None:
        """
        Every data-import URL name still reverses, with the same keyword arguments, to the same path.
        """
        for name, kwargs, expected_path in ROUTES:
            with self.subTest(route=name):
                path = reverse(f'django_ledger:{name}', kwargs={'entity_slug': ENTITY_SLUG, **kwargs})
                self.assertEqual(path, expected_path)


class DataImportListLinkTest(TestCase):
    """
    Checks the link from the import-job list page to the data-import-ofx URL.
    """

    user_model: AbstractBaseUser
    entity_model: EntityModel

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Creates one user and one entity the user administers.
        """
        super().setUpTestData()
        cls.user_model = get_user_model().objects.create_user(username=LINK_USERNAME, password=LINK_PASSWORD)
        cls.entity_model = EntityModel.create_entity(
            name=LINK_ENTITY_NAME,
            use_accrual_method=False,
            fy_start_month=1,
            admin=cls.user_model,
        )

    def test_list_page_links_to_the_data_import_ofx_url(self) -> None:
        """
        The import-job list page renders a link whose href is the data-import-ofx URL for the entity.
        """
        self.client.force_login(self.user_model)
        slug_kwargs = {'entity_slug': self.entity_model.slug}
        response = self.client.get(reverse('django_ledger:import-job-list', kwargs=slug_kwargs))
        self.assertEqual(response.status_code, 200)
        collector = collect_anchors(response.content.decode())
        self.assertIn(reverse('django_ledger:data-import-ofx', kwargs=slug_kwargs), collector.hrefs)


class OFXImportStubTest(TestCase):
    """
    Covers the commercial notice page served at data-import-ofx.
    """

    admin_user: AbstractBaseUser
    outsider_user: AbstractBaseUser
    entity_model: EntityModel
    other_entity_model: EntityModel

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Creates an entity with its admin, and an outsider who administers a different entity.
        """
        super().setUpTestData()
        user_manager = get_user_model().objects
        cls.admin_user = user_manager.create_user(username=STUB_ADMIN_USERNAME, password=STUB_PASSWORD)
        cls.outsider_user = user_manager.create_user(username=STUB_OUTSIDER_USERNAME, password=STUB_PASSWORD)
        cls.entity_model = EntityModel.create_entity(
            name=STUB_ENTITY_NAME,
            use_accrual_method=False,
            fy_start_month=1,
            admin=cls.admin_user,
        )
        cls.other_entity_model = EntityModel.create_entity(
            name=STUB_OTHER_ENTITY_NAME,
            use_accrual_method=False,
            fy_start_month=1,
            admin=cls.outsider_user,
        )

    def entity_url(self, name: str) -> str:
        """
        Reverses a data-import URL name for the test entity.
        """
        return reverse(f'django_ledger:{name}', kwargs={'entity_slug': self.entity_model.slug})

    def stub_url(self) -> str:
        """
        Returns the data-import-ofx URL for the test entity.
        """
        return self.entity_url('data-import-ofx')

    def test_default_upgrade_url_is_the_django_ledger_website(self) -> None:
        """
        The default upgrade link is https://djangoledger.com.
        """
        self.assertEqual(DEFAULT_COMMERCIAL_UPGRADE_URL, EXPECTED_DEFAULT_UPGRADE_URL)

    def test_route_resolves_to_the_stub_view(self) -> None:
        """
        The data-import-ofx path resolves to OFXImportCommercialView under the same URL name.
        """
        match = resolve(self.stub_url())
        self.assertEqual(match.view_name, 'django_ledger:data-import-ofx')
        self.assertIs(match.func.view_class, OFXImportCommercialView)

    def test_authorized_get_renders_the_notice(self) -> None:
        """
        An authorized GET returns 200 with the stub template, the notice and a back link to the import-job list.
        """
        self.client.force_login(self.admin_user)
        response = self.client.get(self.stub_url())
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, STUB_TEMPLATE)
        self.assertContains(response, STUB_MESSAGE)
        collector = collect_anchors(response.content.decode())
        self.assertIn(self.entity_url('import-job-list'), collector.hrefs)

    def test_upgrade_link_defaults_to_the_django_ledger_website(self) -> None:
        """
        Without the setting, the upgrade link points at https://djangoledger.com.
        """
        self.client.force_login(self.admin_user)
        response = self.client.get(self.stub_url())
        collector = collect_anchors(response.content.decode())
        self.assertEqual(collector.hrefs_by_id.get(UPGRADE_LINK_ID), EXPECTED_DEFAULT_UPGRADE_URL)

    @override_settings(DJANGO_LEDGER_COMMERCIAL_UPGRADE_URL=CUSTOM_UPGRADE_URL)
    def test_upgrade_link_follows_the_setting(self) -> None:
        """
        DJANGO_LEDGER_COMMERCIAL_UPGRADE_URL replaces the default upgrade link.
        """
        self.client.force_login(self.admin_user)
        response = self.client.get(self.stub_url())
        collector = collect_anchors(response.content.decode())
        self.assertEqual(collector.hrefs_by_id.get(UPGRADE_LINK_ID), CUSTOM_UPGRADE_URL)
        self.assertNotIn(EXPECTED_DEFAULT_UPGRADE_URL, collector.hrefs)

    def test_page_has_no_upload_form(self) -> None:
        """
        The notice page has no form and no file input.
        """
        self.client.force_login(self.admin_user)
        response = self.client.get(self.stub_url())
        collector = collect_anchors(response.content.decode())
        self.assertEqual(collector.file_inputs, 0)
        self.assertNotContains(response, 'enctype="multipart/form-data"')

    def test_post_is_refused(self) -> None:
        """
        A POST, such as one from an old upload form, gets 405.
        """
        self.client.force_login(self.admin_user)
        response = self.client.post(self.stub_url(), data={'description': 'Old upload'})
        self.assertEqual(response.status_code, 405)

    def test_anonymous_user_is_treated_like_the_list_page(self) -> None:
        """
        An anonymous visitor gets the same status as on the import-job list page.
        """
        stub_response = self.client.get(self.stub_url())
        list_response = self.client.get(self.entity_url('import-job-list'))
        self.assertEqual(stub_response.status_code, list_response.status_code)
        self.assertNotEqual(stub_response.status_code, 200)

    def test_unauthorized_user_is_treated_like_the_list_page(self) -> None:
        """
        A user without access to the entity gets the same status as on the import-job list page.
        """
        self.client.force_login(self.outsider_user)
        stub_response = self.client.get(self.stub_url())
        list_response = self.client.get(self.entity_url('import-job-list'))
        self.assertEqual(stub_response.status_code, list_response.status_code)
        self.assertNotEqual(stub_response.status_code, 200)

    def test_list_page_marks_the_link_as_commercial(self) -> None:
        """
        The import-job list page labels its link to the notice as a commercial feature.
        """
        self.client.force_login(self.admin_user)
        response = self.client.get(self.entity_url('import-job-list'))
        self.assertContains(response, 'Commercial')
        self.assertIn(self.stub_url(), collect_anchors(response.content.decode()).hrefs)
