import re
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from broker.models import Client


class DemoTests(TestCase):
    def load(self):
        out = StringIO()
        call_command("load_demo", stdout=out)
        return re.search(r"Password: (\S+)", out.getvalue())[1]

    @override_settings(DEBUG=False, SAMPLE=False)
    def test_real_installation_refuses_demo_data(self):
        with self.assertRaises(CommandError):
            self.load()
        self.assertFalse(User.objects.exists() or Client.objects.exists())

    @override_settings(DEBUG=False, DEMO=True, SAMPLE=True)
    def test_public_demo_gets_random_password(self):
        password = self.load()
        self.assertEqual(len(password), 14)
        for name in ("admin", "manager", "sales", "accounts"):
            self.assertFalse(self.client.login(username=name, password="demo-pass-1"))
            self.assertTrue(self.client.login(username=name, password=password))

    def test_banner_only_in_demo(self):
        self.assertNotContains(self.client.get("/accounts/login/"), "made-up data")
        with override_settings(DEMO=True):
            page = self.client.get("/accounts/login/")
        self.assertContains(page, "made-up data")
        self.assertContains(page, "noindex")
