"""
Characterization tests for two setting reads in django_ledger.settings.

DJANGO_LEDGER_RECEIPT_NUMBER_PREFIX and DJANGO_LEDGER_ACCOUNT_CODE_USE_PREFIX are read once, when django_ledger.settings
is imported. Each one takes the project's Django setting of the same name when it is set, unchanged, and falls back to a
fixed default otherwise. The defaults below were recorded on the unchanged v0.9.3.1 tree.

Because the values are bound at import time, each test reloads django_ledger.settings inside override_settings and
reloads it again afterwards so later tests see the project's real values.
"""

import importlib
from types import ModuleType

from django.conf import settings as django_settings
from django.test import SimpleTestCase, override_settings

import django_ledger.settings as ledger_settings

RECEIPT_NUMBER_PREFIX_SETTING: str = 'DJANGO_LEDGER_RECEIPT_NUMBER_PREFIX'
ACCOUNT_CODE_USE_PREFIX_SETTING: str = 'DJANGO_LEDGER_ACCOUNT_CODE_USE_PREFIX'

DEFAULT_RECEIPT_NUMBER_PREFIX: str = 'R'
DEFAULT_ACCOUNT_CODE_USE_PREFIX: bool = True

CUSTOM_RECEIPT_NUMBER_PREFIX: str = 'RCPT'


class LedgerSettingsReloadMixIn:
    """
    Reloads django_ledger.settings so it reads the current Django settings, and restores it after each test.
    """

    def reload_ledger_settings(self) -> ModuleType:
        """
        Re-imports django_ledger.settings and returns the reloaded module.
        """
        self.addCleanup(importlib.reload, ledger_settings)
        return importlib.reload(ledger_settings)


class SettingReadsTest(LedgerSettingsReloadMixIn, SimpleTestCase):
    """
    Pins the defaults and the override behavior of the receipt number prefix and account code prefix settings.
    """

    def test_dev_project_leaves_both_settings_unset(self) -> None:
        """
        The test project does not define either setting, so the default tests below exercise the fallback values.
        """
        self.assertFalse(hasattr(django_settings, RECEIPT_NUMBER_PREFIX_SETTING))
        self.assertFalse(hasattr(django_settings, ACCOUNT_CODE_USE_PREFIX_SETTING))

    def test_receipt_number_prefix_defaults_to_r(self) -> None:
        """
        With no project setting, receipts are numbered with the R prefix.
        """
        module = self.reload_ledger_settings()
        self.assertEqual(module.DJANGO_LEDGER_RECEIPT_NUMBER_PREFIX, DEFAULT_RECEIPT_NUMBER_PREFIX)

    def test_account_code_use_prefix_defaults_to_true(self) -> None:
        """
        With no project setting, generated account codes use the role prefix.
        """
        module = self.reload_ledger_settings()
        self.assertIs(module.DJANGO_LEDGER_ACCOUNT_CODE_USE_PREFIX, DEFAULT_ACCOUNT_CODE_USE_PREFIX)

    def test_receipt_number_prefix_reads_its_own_setting(self) -> None:
        """
        A project value for the receipt number prefix is used as given.
        """
        with override_settings(**{RECEIPT_NUMBER_PREFIX_SETTING: CUSTOM_RECEIPT_NUMBER_PREFIX}):
            module = self.reload_ledger_settings()
            self.assertEqual(module.DJANGO_LEDGER_RECEIPT_NUMBER_PREFIX, CUSTOM_RECEIPT_NUMBER_PREFIX)
            self.assertIs(module.DJANGO_LEDGER_ACCOUNT_CODE_USE_PREFIX, DEFAULT_ACCOUNT_CODE_USE_PREFIX)

    def test_account_code_use_prefix_reads_its_own_setting(self) -> None:
        """
        A project value for the account code prefix flag is used as given.
        """
        with override_settings(**{ACCOUNT_CODE_USE_PREFIX_SETTING: False}):
            module = self.reload_ledger_settings()
            self.assertIs(module.DJANGO_LEDGER_ACCOUNT_CODE_USE_PREFIX, False)
            self.assertEqual(module.DJANGO_LEDGER_RECEIPT_NUMBER_PREFIX, DEFAULT_RECEIPT_NUMBER_PREFIX)

    def test_project_values_are_not_converted(self) -> None:
        """
        Values are passed through without type conversion, the same as the other settings in the module.
        """
        overrides = {RECEIPT_NUMBER_PREFIX_SETTING: 0, ACCOUNT_CODE_USE_PREFIX_SETTING: 'no'}
        with override_settings(**overrides):
            module = self.reload_ledger_settings()
            self.assertEqual(module.DJANGO_LEDGER_RECEIPT_NUMBER_PREFIX, 0)
            self.assertEqual(module.DJANGO_LEDGER_ACCOUNT_CODE_USE_PREFIX, 'no')
