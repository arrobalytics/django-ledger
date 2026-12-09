from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from django_ledger.templatetags.django_ledger import default_entity
from django_ledger.utils import get_default_entity_session_key


class DefaultEntityTagTest(SimpleTestCase):
    def _render(self, session_data):
        request = SimpleNamespace(session=session_data)
        context = {'user': object(), 'request': request}
        with patch('django_ledger.templatetags.django_ledger.EntityFilterForm') as form_cls:
            result = default_entity(context)
        return form_cls, result

    def test_no_session_entity(self):
        form_cls, _ = self._render({})
        self.assertNotIn('current_entity_uuid', form_cls.call_args.kwargs)

    def test_session_entity_without_uuid(self):
        # the session entry exists but has no 'entity_uuid' key
        form_cls, _ = self._render({get_default_entity_session_key(): {}})
        self.assertNotIn('current_entity_uuid', form_cls.call_args.kwargs)
