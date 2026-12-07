"""
Characterization tests for the navbar logout control.

Every signed-in page renders the shared navbar, and the navbar carries the logout control. These tests pin what that
control does today: it is a form that POSTs to the django_ledger logout URL with a CSRF token, a plain GET to the
logout URL does not end the session, a POST without a token is refused when CSRF checks are on, and the login page
shows no logout control at all. The tests read the rendered HTML structurally and never compare markup text.
"""

from dataclasses import dataclass, field
from html.parser import HTMLParser

from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.test import Client, TestCase
from django.urls import reverse

USERNAME: str = 'navbar-logout-user'
PASSWORD: str = 'navbar-logout-password'
LOGOUT_BUTTON_ID: str = 'djl-el=logout-button-nav'
CSRF_FIELD_NAME: str = 'csrfmiddlewaretoken'


@dataclass
class ParsedForm:
    """
    One form found in a rendered page: its method, its action, its input fields and the ids of its buttons.
    """

    method: str
    action: str
    inputs: dict[str, str] = field(default_factory=dict)
    button_ids: list[str] = field(default_factory=list)
    submit_buttons: int = 0


class FormCollector(HTMLParser):
    """
    Collects every form in an HTML document with the inputs and buttons nested inside it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[ParsedForm] = []
        self.current_form: ParsedForm | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """
        Opens a form, or records an input or button inside the form that is open.
        """
        attributes = {name: value or '' for name, value in attrs}
        if tag == 'form':
            self.current_form = ParsedForm(
                method=attributes.get('method', 'get').lower(),
                action=attributes.get('action', ''),
            )
            self.forms.append(self.current_form)
        elif self.current_form is not None and tag == 'input':
            self.current_form.inputs[attributes.get('name', '')] = attributes.get('value', '')
        elif self.current_form is not None and tag == 'button':
            if 'id' in attributes:
                self.current_form.button_ids.append(attributes['id'])
            if attributes.get('type', 'submit').lower() == 'submit':
                self.current_form.submit_buttons += 1

    def handle_endtag(self, tag: str) -> None:
        """
        Closes the form that is open.
        """
        if tag == 'form':
            self.current_form = None


class NavbarLogoutTest(TestCase):
    """
    Pins the navbar logout control and the logout view it posts to.
    """

    user_model: AbstractBaseUser

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Creates one user that every test signs in as.
        """
        super().setUpTestData()
        cls.user_model = get_user_model().objects.create_user(username=USERNAME, password=PASSWORD)

    @staticmethod
    def logout_url() -> str:
        """
        Returns the django_ledger logout URL.
        """
        return reverse('django_ledger:logout')

    def parse_forms(self, html: str) -> list[ParsedForm]:
        """
        Returns every form found in the rendered HTML.
        """
        collector = FormCollector()
        collector.feed(html)
        collector.close()
        return collector.forms

    def logout_forms(self, html: str) -> list[ParsedForm]:
        """
        Returns the forms in the rendered HTML whose action is the logout URL.
        """
        return [form for form in self.parse_forms(html) if form.action == self.logout_url()]

    def assert_signed_in(self, client: Client) -> None:
        """
        Fails unless the client's session still holds a signed-in user.
        """
        self.assertIn(SESSION_KEY, client.session)

    def assert_signed_out(self, client: Client) -> None:
        """
        Fails unless the client's session no longer holds a signed-in user.
        """
        self.assertNotIn(SESSION_KEY, client.session)

    def test_signed_in_page_has_one_logout_form(self) -> None:
        """
        The dashboard renders exactly one form that POSTs to the logout URL.
        """
        self.client.force_login(self.user_model)
        response = self.client.get(reverse('django_ledger:home'))
        self.assertEqual(response.status_code, 200)
        forms = self.logout_forms(response.content.decode())
        self.assertEqual(len(forms), 1)
        self.assertEqual(forms[0].method, 'post')

    def test_logout_form_carries_csrf_token_and_button(self) -> None:
        """
        The logout form holds a non-empty CSRF token and the navbar logout submit button.
        """
        self.client.force_login(self.user_model)
        response = self.client.get(reverse('django_ledger:home'))
        logout_form = self.logout_forms(response.content.decode())[0]
        self.assertTrue(logout_form.inputs.get(CSRF_FIELD_NAME))
        self.assertIn(LOGOUT_BUTTON_ID, logout_form.button_ids)
        self.assertEqual(logout_form.submit_buttons, 1)

    def test_post_ends_session_and_redirects_to_login(self) -> None:
        """
        A POST to the logout URL ends the session and redirects to the login page.
        """
        self.client.force_login(self.user_model)
        response = self.client.post(self.logout_url())
        self.assertRedirects(response, reverse('django_ledger:login'), fetch_redirect_response=False)
        self.assert_signed_out(self.client)

    def test_get_does_not_end_session(self) -> None:
        """
        A GET to the logout URL is refused and the user stays signed in.
        """
        self.client.force_login(self.user_model)
        response = self.client.get(self.logout_url())
        self.assertEqual(response.status_code, 405)
        self.assert_signed_in(self.client)

    def test_post_without_token_is_refused(self) -> None:
        """
        With CSRF checks on, a POST to the logout URL without a token is refused and the user stays signed in.
        """
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user_model)
        response = client.post(self.logout_url())
        self.assertEqual(response.status_code, 403)
        self.assert_signed_in(client)

    def test_rendered_form_logs_out_with_csrf_checks_on(self) -> None:
        """
        With CSRF checks on, submitting the rendered logout form with its own token ends the session.
        """
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user_model)
        page = client.get(reverse('django_ledger:home'))
        logout_form = self.logout_forms(page.content.decode())[0]
        response = client.post(logout_form.action, data=logout_form.inputs)
        self.assertEqual(response.status_code, 302)
        self.assert_signed_out(client)

    def test_login_page_has_no_logout_form(self) -> None:
        """
        The login page, seen by an anonymous visitor, has no form that posts to the logout URL.
        """
        response = self.client.get(reverse('django_ledger:login'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.logout_forms(response.content.decode()), [])
        self.assertNotIn(LOGOUT_BUTTON_ID, response.content.decode())
