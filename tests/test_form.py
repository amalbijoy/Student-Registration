import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "student_registration.py")


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        client = patch("supabase.create_client")
        self.client = client.start()
        self.addCleanup(client.stop)
        self.table = self.client.return_value.table.return_value
        self.app = AppTest.from_file(APP, default_timeout=15)
        self.app.secrets["SUPABASE_URL"] = "https://example.invalid"
        self.app.secrets["SUPABASE_KEY"] = "test-placeholder"

    def click(self, label):
        next(button for button in self.app.button if button.label == label).click().run()
        self.assertFalse(self.app.exception)

    def test_missing_credentials_stop_before_connecting(self):
        self.app.secrets["SUPABASE_URL"] = ""
        with patch.dict(os.environ, {"SUPABASE_URL": ""}):
            self.app.run()
        self.assertIn("Missing Supabase configuration", self.app.error[0].value)
        self.client.assert_not_called()

    def test_blank_insert_does_not_write(self):
        self.app.run()
        self.click("Insert")
        self.assertIn("fill all fields", self.app.warning[0].value)
        self.table.insert.assert_not_called()

    def test_search_and_clear(self):
        row = dict(rollno="TEST1", name="Example", dept="IT", contact_no="000", mailid="test@example.invalid")
        self.table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[row])
        self.app.run()
        self.app.text_input(key="rollno").set_value("TEST1")
        self.click("Search")
        self.assertEqual(self.app.text_input(key="name").value, row["name"])
        self.assertEqual(self.app.selectbox(key="dept").value, "IT")
        self.click("Clear")
        self.assertEqual(self.app.text_input(key="rollno").value, "")
