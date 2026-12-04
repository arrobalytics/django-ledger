"""
Characterization tests for the module-level setup in django_ledger.tests.test_views.base.

The view test base exposes UserModel, the project's active user model, and DjangoLedgerViewTestCase with its URL and
assertion helpers. These tests pin those names and signatures so a rewrite of the module's setup lines keeps them.
"""

import inspect

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase

from django_ledger.tests.test_base import DjangoLedgerBaseTest
from django_ledger.tests.test_views import base as view_test_base

HELPER_PARAMETERS: dict[str, tuple[str, ...]] = {
    'get_entity': ('self',),
    'entity_kwargs': ('self', 'extra'),
    'reverse_entity': ('self', 'name', 'extra'),
    'foreign_entity_kwargs': ('self', 'extra'),
    'reverse_foreign': ('self', 'name', 'extra'),
    'assert_login_required': ('self', 'url', 'method', 'request_kwargs'),
    'assert_unauthorized_entity': ('self', 'url', 'method', 'request_kwargs'),
    'assert_get_ok': ('self', 'url', 'expected_status'),
    'assert_post_ok': ('self', 'url', 'data', 'expected_statuses'),
    'assert_action_requires_post': ('self', 'url'),
    'assert_list_contains_no_foreign_entity': ('self', 'url', 'foreign_text'),
    'with_query': ('self', 'url', 'params'),
}


class ViewTestBaseModuleTest(SimpleTestCase):
    """
    Pins the public names of the view test base module.
    """

    def test_user_model_is_the_active_user_model(self) -> None:
        """
        UserModel is the model returned by get_user_model().
        """
        self.assertIs(view_test_base.UserModel, get_user_model())

    def test_view_test_case_extends_the_ledger_base_test(self) -> None:
        """
        DjangoLedgerViewTestCase builds on DjangoLedgerBaseTest.
        """
        self.assertTrue(issubclass(view_test_base.DjangoLedgerViewTestCase, DjangoLedgerBaseTest))

    def test_helper_signatures_are_unchanged(self) -> None:
        """
        Each URL and assertion helper keeps its parameter names.
        """
        for helper_name, expected in HELPER_PARAMETERS.items():
            with self.subTest(helper=helper_name):
                helper = getattr(view_test_base.DjangoLedgerViewTestCase, helper_name)
                self.assertEqual(tuple(inspect.signature(helper).parameters), expected)

    def test_reverse_entity_builds_entity_scoped_urls(self) -> None:
        """
        reverse_entity resolves a django_ledger URL name with the entity slug filled in.
        """
        test_case = view_test_base.DjangoLedgerViewTestCase(methodName='run')
        test_case.get_entity = lambda: type('Entity', (), {'slug': 'acme-slug'})()
        url = test_case.reverse_entity('customer-estimate-list')
        self.assertIn('acme-slug', url)
