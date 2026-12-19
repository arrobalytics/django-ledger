"""
Checks that the free package no longer contains any way to import OFX files.

0.9.4.1 removed the OFX parser module, the upload form, the upload view and its template, and the ofxtools dependency.
The data-import-ofx URL now serves a commercial notice page, which test_views.test_data_import covers. These tests make
sure none of the removed pieces come back.
"""

import importlib
import pkgutil
import sys
import tomllib
from importlib.util import find_spec
from pathlib import Path

from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.test import SimpleTestCase

import django_ledger
from django_ledger import forms as ledger_forms
from django_ledger import views as ledger_views
from django_ledger.forms import data_import as data_import_forms
from django_ledger.version import PYPROJECT_PATH
from django_ledger.views import data_import as data_import_views

PACKAGE_DIR: Path = Path(django_ledger.__file__).resolve().parent
THIS_FILE: Path = Path(__file__).resolve()
TESTS_PACKAGE: str = 'django_ledger.tests'
OFX_LIBRARY: str = 'ofxtools'
REMOVED_MODULE: str = 'django_ledger.io.ofx'
REMOVED_FORM: str = 'ImportJobModelCreateForm'
REMOVED_VIEW: str = 'ImportJobModelCreateView'
REMOVED_TEMPLATE: str = 'django_ledger/data_import/import_job_create.html'
FORBIDDEN_NAMES: tuple[str, ...] = (OFX_LIBRARY, 'OFXFileManager', 'OFXTree')
SOURCE_SUFFIXES: tuple[str, ...] = ('.py', '.html')


class OFXRemovedTest(SimpleTestCase):
    """
    Confirms that the OFX parser, upload form, upload view, upload template and ofxtools are gone.
    """

    def test_parser_module_is_gone(self) -> None:
        """
        django_ledger.io.ofx no longer exists.
        """
        self.assertIsNone(find_spec(REMOVED_MODULE))

    def test_upload_form_is_gone(self) -> None:
        """
        The OFX upload form is not defined or exported anymore.
        """
        self.assertFalse(hasattr(data_import_forms, REMOVED_FORM))
        self.assertFalse(hasattr(ledger_forms, REMOVED_FORM))

    def test_upload_view_is_gone(self) -> None:
        """
        The OFX upload view is not defined or exported anymore.
        """
        self.assertFalse(hasattr(data_import_views, REMOVED_VIEW))
        self.assertFalse(hasattr(ledger_views, REMOVED_VIEW))

    def test_upload_template_is_gone(self) -> None:
        """
        The upload template no longer ships with the package.
        """
        with self.assertRaises(TemplateDoesNotExist):
            get_template(REMOVED_TEMPLATE)

    def test_package_modules_do_not_import_ofxtools(self) -> None:
        """
        Importing every non-test module in the package does not import ofxtools.
        """
        for module_info in pkgutil.walk_packages(django_ledger.__path__, prefix='django_ledger.'):
            if module_info.name.startswith(TESTS_PACKAGE):
                continue
            importlib.import_module(module_info.name)
        self.assertNotIn(OFX_LIBRARY, sys.modules)

    def test_package_source_has_no_ofx_parser_names(self) -> None:
        """
        No Python module or template in the package mentions ofxtools or the old parser classes.
        """
        for path in PACKAGE_DIR.rglob('*'):
            if path.suffix not in SOURCE_SUFFIXES or path == THIS_FILE:
                continue
            text = path.read_text(encoding='utf-8')
            for name in FORBIDDEN_NAMES:
                with self.subTest(path=str(path.relative_to(PACKAGE_DIR)), name=name):
                    self.assertNotIn(name, text)

    def test_ofxtools_is_not_a_dependency(self) -> None:
        """
        ofxtools is not listed in the project dependencies or optional extras.
        """
        if not PYPROJECT_PATH.is_file():
            self.skipTest('pyproject.toml is only available in a source checkout.')
        project = tomllib.loads(PYPROJECT_PATH.read_text(encoding='utf-8'))['project']
        requirements = list(project.get('dependencies', []))
        for extra in project.get('optional-dependencies', {}).values():
            requirements.extend(extra)
        self.assertFalse([requirement for requirement in requirements if requirement.lower().startswith(OFX_LIBRARY)])
