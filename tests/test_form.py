import os
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

import streamlit as st
from postgrest.exceptions import APIError
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "student_registration.py")


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        self.addCleanup(st.cache_resource.clear)
        client = patch("supabase.create_client")
        self.client = client.start()
        self.addCleanup(client.stop)
        self.table = self.client.return_value.table.return_value
        for action in (self.table.update, self.table.delete):
            filters = action.return_value.eq.return_value
            filters.eq.return_value = filters
            filters.is_.return_value = filters
        self.app = AppTest.from_file(APP, default_timeout=15)
        self.app.secrets["SUPABASE_URL"] = "https://example.invalid"
        self.app.secrets["SUPABASE_KEY"] = "test-placeholder"

    def click(self, label):
        next(button for button in self.app.button if button.label == label).click().run()
        self.assertFalse(self.app.exception)

    def fill_form(
        self,
        rollno="22CS001",
        name="Alice O'Brien",
        dept="CSE",
        contact_no="+91 98765 43210",
        mailid="alice@example.invalid",
    ):
        self.app.text_input(key="rollno").set_value(rollno)
        self.app.text_input(key="name").set_value(name)
        self.app.selectbox(key="dept").set_value(dept)
        self.app.text_input(key="contact_no").set_value(contact_no)
        self.app.text_input(key="mailid").set_value(mailid)

    def button_bar_columns(self):
        # The 6-column button bar is the first row of columns rendered in the app.
        return self.app.columns[:6]

    def assert_nothing_rendered_in_button_bar(self):
        for col in self.button_bar_columns():
            self.assertFalse(col.error)
            self.assertFalse(col.warning)
            self.assertFalse(col.success)
            self.assertFalse(col.info)
            self.assertFalse(col.dataframe)

    def test_missing_credentials_stop_before_connecting(self):
        self.app.secrets["SUPABASE_URL"] = ""
        with patch.dict(os.environ, {"SUPABASE_URL": ""}):
            self.app.run()
        self.assertIn("Missing Supabase configuration", self.app.error[0].value)
        self.client.assert_not_called()

    def test_whitespace_secret_falls_back_to_env(self):
        self.app.secrets["SUPABASE_URL"] = "   "
        with patch.dict(os.environ, {"SUPABASE_URL": "https://env.example.invalid"}):
            self.app.run()
        self.assertFalse(self.app.error)
        self.client.assert_called_once_with(
            "https://env.example.invalid", "test-placeholder"
        )

    def test_client_init_failure_stops_gracefully(self):
        self.client.side_effect = ValueError("Invalid URL")
        self.app.run()
        self.assertIn("Failed to initialize Supabase client", self.app.error[0].value)
        self.assertFalse(self.app.button)

    def test_supabase_client_cached_across_reruns_and_keyed_by_credentials(self):
        self.app.run()
        self.click("Insert")
        self.click("Clear")
        self.client.assert_called_once_with("https://example.invalid", "test-placeholder")

        self.app.secrets["SUPABASE_KEY"] = "rotated-placeholder"
        self.app.run()
        self.assertEqual(self.client.call_count, 2)
        self.client.assert_called_with("https://example.invalid", "rotated-placeholder")

    def test_blank_insert_does_not_write(self):
        self.app.run()
        self.click("Insert")
        self.assertIn("fill all fields", self.app.warning[0].value)
        self.assert_nothing_rendered_in_button_bar()
        self.table.insert.assert_not_called()

    def test_insert_validation_rejects_invalid_fields(self):
        self.app.run()
        cases = [
            (dict(rollno="BAD ROLL"), "Roll No must be"),
            (dict(name="Alice123"), "Name must be"),
            (dict(name="12345"), "Name must be"),
            (dict(contact_no="12345"), "valid Contact Number"),
            (dict(contact_no="((((5551234"), "valid Contact Number"),
            (dict(contact_no="1---2()34567"), "valid Contact Number"),
            (dict(contact_no="5551234-"), "valid Contact Number"),
            (dict(contact_no="98765abc10"), "valid Contact Number"),
            (dict(contact_no="1234567890123456"), "valid Contact Number"),
            (dict(mailid="not-an-email"), "valid email address"),
            (dict(mailid="a..b@example.com"), "valid email address"),
            (dict(mailid="a@b.c"), "valid email address"),
            (dict(mailid="a@-example.com"), "valid email address"),
        ]
        for overrides, expected in cases:
            with self.subTest(overrides=overrides):
                self.fill_form(**overrides)
                self.click("Insert")
                self.assertIn(expected, self.app.warning[0].value)
                self.assert_nothing_rendered_in_button_bar()
        self.table.insert.assert_not_called()

    def test_insert_valid_student_and_duplicate_key_error(self):
        self.table.insert.return_value.execute.return_value = SimpleNamespace(data=[{
            "rollno": "24/CS-01", "name": "José O'Brien", "dept": "CSE (AI & ML)",
            "contact_no": "+91 98765 43210", "mailid": "jose.obrien+lab@example.invalid",
            "registration_id": 8,
        }])
        self.app.run()
        self.fill_form(
            rollno=" 24/CS-01 ",
            name=" José O'Brien ",
            dept="CSE (AI & ML)",
            contact_no=" +91 98765 43210 ",
            mailid=" jose.obrien+lab@example.invalid ",
        )
        self.click("Insert")
        self.assertIn("Student inserted successfully", self.app.success[0].value)
        self.assert_nothing_rendered_in_button_bar()
        self.table.insert.assert_called_once_with(
            {
                "rollno": "24/CS-01",
                "name": "José O'Brien",
                "dept": "CSE (AI & ML)",
                "contact_no": "+91 98765 43210",
                "mailid": "jose.obrien+lab@example.invalid",
            }
        )

        self.table.insert.return_value.execute.side_effect = APIError(
            {"message": "duplicate key value", "code": "23505"}
        )
        self.click("Insert")
        self.assertIn("already exists", self.app.error[0].value)
        self.assert_nothing_rendered_in_button_bar()

    def test_unconfirmed_insert_preserves_draft_and_blocks_blind_retries(self):
        self.app.run()
        for rows in ([], None, [{}], [{"rollno": "OTHER"}], [{"rollno": "22CS001"}],
                     [{"rollno": "22CS001"}, {"rollno": "OTHER"}]):
            with self.subTest(rows=rows):
                self.click("Clear")
                self.fill_form()
                self.table.insert.reset_mock()
                self.table.insert.return_value.execute.return_value = SimpleNamespace(data=rows)
                self.click("Insert")
                self.assertFalse(self.app.success)
                self.assertIn("Could not confirm", self.app.warning[0].value)
                self.assertEqual(self.app.text_input(key="name").value, "Alice O'Brien")
                self.assertEqual(self.app.text_input(key="rollno").value, "22CS001")
                self.click("Insert")
                self.click("Update")
                self.assertIn("Search", self.app.warning[0].value)
                self.table.insert.assert_called_once()
                self.table.update.assert_not_called()

    def test_manual_saves_bind_the_draft_until_search_or_clear(self):
        self.table.insert.return_value.execute.return_value = SimpleNamespace(
            data=[dict(rollno="S1", name="Alex", dept="CSE", contact_no="+91 98765 43210",
                       mailid="alice@example.invalid")]
        )
        self.table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(
            data=[dict(rollno="S1", name="Alex", dept="CSE", contact_no="+91 98765 43210",
                       mailid="alice@example.invalid")]
        )
        self.table.update.return_value.eq.return_value.execute.return_value = SimpleNamespace(
            data=[{"rollno": "S1"}]
        )
        self.app.run()
        for operation in ("Insert", "Update"):
            with self.subTest(operation=operation):
                self.click("Clear")
                self.fill_form(rollno=" S1 ", name="Alex")
                self.click(operation)
                self.assertTrue(self.app.success)
                self.table.reset_mock()
                self.app.text_input(key="rollno").set_value("S2")
                for button in ("Update", "Insert"):
                    self.click(button)
                    self.assertIn("Search for this Roll No", self.app.warning[0].value)
                self.table.update.assert_not_called()
                self.table.insert.assert_not_called()
                self.assertEqual(self.app.text_input(key="name").value, "Alex")

                self.app.text_input(key="rollno").set_value("S1")
                self.click("Update")
                self.table.update.return_value.eq.assert_called_once_with("rollno", "S1")
        self.click("Clear")
        self.fill_form(rollno="S2", name="Robin")
        self.click("Insert")
        self.assertEqual(self.table.insert.call_args.args[0]["rollno"], "S2")

    def test_concurrent_edit_refuses_the_write_and_keeps_the_draft(self):
        row = dict(rollno="S1", name="Alex", dept="IT", contact_no="9001112233",
                   mailid="alex@example.test")
        self.table.select.return_value.eq.return_value.execute.side_effect = (
            lambda: SimpleNamespace(data=[dict(row)])
        )

        def update(data):
            filters = {}
            def eq(key, value):
                filters[key] = value
                return query
            def execute():
                if any(row[key] != value for key, value in filters.items()):
                    return SimpleNamespace(data=[])
                row.update(data)
                return SimpleNamespace(data=[dict(row)])
            query = SimpleNamespace(eq=eq, execute=execute)
            return query

        self.table.update.side_effect = update
        self.app.run()
        self.app.text_input(key="rollno").set_value("S1")
        self.click("Search")
        row["contact_no"] = "9335551234"
        self.app.text_input(key="mailid").set_value("new@example.test")
        for _ in range(2):
            self.click("Update")
            self.assertEqual(row["contact_no"], "9335551234")
            self.assertEqual(row["mailid"], "alex@example.test")
            self.assertIn("changed", self.app.error[0].value)
            self.assertEqual(self.app.text_input(key="mailid").value, "new@example.test")
        self.click("Search")
        for email in ("new@example.test", "another@example.test"):
            self.app.text_input(key="mailid").set_value(email)
            self.click("Update")
            self.assertTrue(self.app.success)
            self.assertEqual(row["mailid"], email)
            self.assertEqual(row["contact_no"], "9335551234")

    def test_manual_update_reviews_current_values_before_replacing_them(self):
        row = dict(rollno="22CS001", name="Alex", dept=None, contact_no="9001112233",
                   mailid="alex@example.test")
        self.table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[row])
        self.app.run()
        self.fill_form()
        self.click("Update")
        self.table.update.assert_not_called()
        self.assertIn("Review", self.app.warning[0].value)
        self.click("Update")
        query = self.table.update.return_value.eq.return_value
        query.is_.assert_called_once_with("dept", "null")
        query.eq.assert_any_call("contact_no", "9001112233")
        query.execute.assert_called_once()

    def test_insert_snapshot_guards_the_next_update(self):
        self.table.insert.return_value.execute.return_value = SimpleNamespace(
            data=[dict(rollno="22CS001", name="Alice O'Brien", dept="CSE",
                       contact_no="+91 98765 43210", mailid="alice@example.invalid")]
        )
        self.app.run()
        self.fill_form()
        self.click("Insert")
        self.app.text_input(key="name").set_value("Robin")
        self.click("Update")
        query = self.table.update.return_value.eq.return_value
        query.eq.assert_any_call("name", "Alice O'Brien")

    def test_search_and_clear(self):
        row = dict(
            rollno="TEST1",
            name="Example",
            dept="IT",
            contact_no="000",
            mailid="test@example.invalid",
        )
        self.table.select.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[row])
        )
        self.app.run()
        self.app.text_input(key="rollno").set_value("TEST1")
        self.click("Search")
        self.assertEqual(self.app.text_input(key="name").value, row["name"])
        self.assertEqual(self.app.selectbox(key="dept").value, "IT")
        self.assertIn("Student found.", self.app.success[0].value)
        self.assert_nothing_rendered_in_button_bar()
        self.click("Clear")
        self.assertEqual(self.app.text_input(key="rollno").value, "")

    def test_search_draft_cannot_be_applied_to_another_student(self):
        first = dict(rollno="S1", name="Alex", dept="IT", contact_no="(555) 123-4567",
                     mailid="alex@example.test")
        second = dict(first, rollno="S2", name="Robin", contact_no="+1 (555) 123-4567")
        self.table.select.return_value.eq.return_value.execute.side_effect = [
            SimpleNamespace(data=[first]), OSError("offline"), SimpleNamespace(data=[]),
            SimpleNamespace(data=[first]), SimpleNamespace(data=[second]),
        ]
        self.table.update.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[second])
        self.app.run()
        self.app.text_input(key="rollno").set_value("S1")
        self.click("Search")
        self.app.text_input(key="rollno").set_value("S2")
        self.click("Update")
        self.table.update.assert_not_called()
        for _ in range(3):
            self.click("Search")
            self.click("Update")
            self.assertIn("Search for this Roll No", self.app.warning[0].value)
            self.click("Insert")
            self.table.insert.assert_not_called()
            self.table.update.assert_not_called()
        self.click("Search")
        self.click("Update")
        self.table.update.return_value.eq.assert_called_once_with("rollno", "S2")
        self.assertEqual(self.table.update.call_args.args[0]["name"], "Robin")

    def test_clear_after_a_failed_lookup_restores_manual_entry(self):
        self.table.select.return_value.eq.return_value.execute.side_effect = OSError("offline")
        self.app.run()
        self.fill_form()
        self.click("Search")
        self.click("Update")
        self.table.update.assert_not_called()
        self.click("Clear")
        self.fill_form()
        self.click("Insert")
        self.table.insert.assert_called_once()

    def test_search_preserves_unknown_department_and_update_keeps_it(self):
        row = dict(
            rollno="LEGACY1",
            name="Legacy Student",
            dept="BIO",
            contact_no="9876543210",
            mailid="legacy@example.invalid",
        )
        self.table.select.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[row])
        )
        self.table.update.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[row])
        )
        self.app.run()
        self.app.text_input(key="rollno").set_value("LEGACY1")
        self.click("Search")

        self.assertEqual(self.app.selectbox(key="dept").value, "BIO")
        self.assertIn("BIO", self.app.warning[0].value)
        self.assertIn("preserved", self.app.warning[0].value)

        # Updating preserves the unknown department instead of resetting to CSE.
        self.app.text_input(key="contact_no").set_value("9123456789")
        self.click("Update")
        self.assertIn("Student updated successfully", self.app.success[0].value)
        self.table.update.assert_called_once_with(
            {
                "name": "Legacy Student",
                "dept": "BIO",
                "contact_no": "9123456789",
                "mailid": "legacy@example.invalid",
            }
        )

        # Inserting a brand-new record still requires a standard department.
        self.app.text_input(key="rollno").set_value("NEW1")
        self.click("Insert")
        self.assertIn("valid department", self.app.warning[0].value)
        self.table.insert.assert_not_called()

    def test_search_empty_department_preserves_null_until_selected(self):
        row = dict(
            rollno="EMPTYDEPT",
            name="Student Name",
            dept=None,
            contact_no="9876543210",
            mailid="student@example.invalid",
        )
        self.table.select.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[row])
        )
        self.app.run()
        self.app.text_input(key="rollno").set_value("EMPTYDEPT")
        self.click("Search")
        self.assertEqual(self.app.selectbox(key="dept").value, "")
        self.assertIn("empty in the database", self.app.warning[0].value)
        self.app.text_input(key="mailid").set_value("new@example.test")
        self.click("Update")
        self.assertTrue(self.app.success)
        self.assertNotIn("dept", self.table.update.call_args.args[0])
        self.app.selectbox(key="dept").set_value("CSE")
        self.click("Update")
        self.assertTrue(self.app.success)
        self.assertEqual(self.table.update.call_args.args[0]["dept"], "CSE")
        query = self.table.update.return_value.eq.return_value
        self.assertEqual(query.is_.call_args_list, [call("dept", "null")] * 2)

    def test_generated_identity_is_checked_after_search_and_successful_update(self):
        row = dict(rollno="S1", name="Alex", dept="IT", contact_no="9001112233",
                   mailid="alex@example.test", registration_id=7)
        self.table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[row])
        query = self.table.update.return_value.eq.return_value
        query.execute.side_effect = [SimpleNamespace(data=[row]), SimpleNamespace(data=[])]
        self.app.run()
        self.app.text_input(key="rollno").set_value("S1")
        self.click("Search")
        self.app.text_input(key="mailid").set_value("first@example.test")
        self.click("Update")
        self.assertTrue(self.app.success)
        row.update(mailid="first@example.test", registration_id=8)
        self.app.text_input(key="mailid").set_value("second@example.test")
        self.click("Update")
        self.assertIn("changed", self.app.error[0].value)
        self.assertEqual(query.eq.call_args_list.count(call("registration_id", 7)), 2)
        self.assertNotIn("registration_id", self.table.update.call_args.args[0])
        self.assertEqual(self.app.text_input(key="mailid").value, "second@example.test")
        self.click("Delete")
        self.assertIn("changed", self.app.error[0].value)

    def test_typographic_apostrophe_and_inserted_identity_survive_update(self):
        row = dict(rollno="22CS001", name="O’Connor", dept="CSE", contact_no="+91 98765 43210",
                   mailid="alice@example.invalid", registration_id=42)
        self.table.insert.return_value.execute.return_value = SimpleNamespace(data=[row])
        self.app.run()
        self.fill_form(name="O’Connor")
        self.click("Insert")
        self.assertTrue(self.app.success)
        self.app.text_input(key="name").set_value("A. O’Connor")
        self.click("Update")
        self.assertTrue(self.app.success)
        self.table.update.return_value.eq.return_value.eq.assert_any_call("registration_id", 42)
        self.assertEqual(self.table.update.call_args.args[0]["name"], "A. O’Connor")

    def test_update_validation_and_not_found(self):
        self.table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[])
        self.table.update.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[])
        )
        self.app.run()
        self.click("Update")
        self.assertIn("Please enter Roll No", self.app.warning[0].value)

        self.fill_form(mailid="bad-email")
        self.click("Update")
        self.assertIn("valid email address", self.app.warning[0].value)
        self.table.update.assert_not_called()

        self.fill_form()
        self.click("Update")
        self.assertIn("Roll Number not found", self.app.error[0].value)
        self.assert_nothing_rendered_in_button_bar()

    def mock_delete_selection(self, *rollnos):
        self.table.select.return_value.eq.return_value.execute.side_effect = [
            SimpleNamespace(data=[{"rollno": rollno, "name": "Alex"}]) for rollno in rollnos
        ]

    def test_delete_two_step_cancel_and_confirm(self):
        self.mock_delete_selection("TEST1", "TEST1")
        self.table.delete.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[{"rollno": "TEST1"}])
        )
        self.app.run()
        self.app.text_input(key="rollno").set_value("TEST1")
        self.click("Delete")

        self.table.delete.assert_not_called()
        self.assertIn("Confirm deletion of Roll No 'TEST1'", self.app.warning[0].value)
        self.assert_nothing_rendered_in_button_bar()
        self.click("Cancel")
        self.table.delete.assert_not_called()
        self.assertIn("Deletion cancelled", self.app.info[0].value)
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))

        self.click("Delete")
        self.click("Confirm Delete")
        self.table.delete.assert_called_once()
        self.table.delete.return_value.eq.assert_called_with("rollno", "TEST1")
        self.assertEqual(self.app.text_input(key="rollno").value, "")
        self.assertIn("Student deleted", self.app.success[0].value)
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))
        self.assert_nothing_rendered_in_button_bar()

    def test_delete_prompt_clears_when_rollno_changes_or_form_cleared(self):
        self.mock_delete_selection("TEST1", "TEST2", "TEST1")
        self.app.run()
        self.app.text_input(key="rollno").set_value("TEST1")
        self.click("Delete")
        self.assertTrue(any(b.label == "Confirm Delete" for b in self.app.button))

        # Editing Roll No invalidates the pending confirmation before deletion.
        self.app.text_input(key="rollno").set_value("TEST2").run()
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))
        self.table.delete.assert_not_called()

        # Clicking Clear also cancels a pending confirmation.
        self.click("Delete")
        self.assertTrue(any(b.label == "Confirm Delete" for b in self.app.button))
        self.click("Clear")
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))
        self.table.delete.assert_not_called()

        # Changing Roll No and clicking Confirm Delete in the same batch refuses to delete.
        self.app.text_input(key="rollno").set_value("TEST1")
        self.click("Delete")
        self.app.text_input(key="rollno").set_value("TEST2")
        self.click("Confirm Delete")
        self.assertIn("Roll No changed", self.app.info[0].value)
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))
        self.table.delete.assert_not_called()

    def test_delete_conflict_keeps_replacement_and_draft(self):
        row = dict(rollno="TEST1", name="Alex ", dept=None, contact_no="1234567",
                   mailid="alex@example.test", registration_id=8)
        self.table.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[row])
        query = self.table.delete.return_value.eq.return_value
        query.execute.return_value = SimpleNamespace(data=[])
        self.app.run()
        self.fill_form(rollno="TEST1", name="Draft")
        self.click("Delete")
        self.assertEqual(self.app.dataframe[0].value.loc[0, "name"], "Alex ")
        row.update(name="Riya", registration_id=9)
        self.click("Confirm Delete")
        self.table.delete.return_value.eq.assert_called_once_with("rollno", "TEST1")
        self.assertEqual(query.eq.call_args_list, [
            call("name", "Alex "), call("contact_no", "1234567"),
            call("mailid", "alex@example.test"), call("registration_id", 8),
        ])
        query.is_.assert_called_once_with("dept", "null")
        query.execute.assert_called_once()
        self.assertIn("changed", self.app.error[0].value)
        self.assertEqual(self.app.text_input(key="name").value, "Draft")
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))

    def test_delete_rejects_changed_search_results_before_confirmation(self):
        self.table.select.return_value.eq.return_value.execute.side_effect = [
            SimpleNamespace(data=[dict(rollno="TEST1", name=name)]) for name in ("Alex", "Riya")
        ]
        self.app.run()
        self.app.text_input(key="rollno").set_value("TEST1")
        self.click("Search")
        self.click("Delete")
        self.assertIn("changed", self.app.error[0].value)
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))
        self.table.delete.assert_not_called()

    def test_delete_requires_a_successful_lookup(self):
        self.table.select.return_value.eq.return_value.execute.side_effect = [
            SimpleNamespace(data=[]), SimpleNamespace(data=[dict(rollno="OTHER")]),
            RuntimeError("network down"),
        ]
        self.app.run()
        self.app.text_input(key="rollno").set_value("TEST1")
        for error in ("not found", "not found", "network down"):
            self.click("Delete")
            self.assertIn(error, self.app.error[0].value)
            self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))
        self.table.delete.assert_not_called()

    def test_delete_not_found_and_error_clear_confirmation(self):
        self.mock_delete_selection("MISSING", "MISSING")
        self.table.delete.return_value.eq.return_value.execute.return_value = (
            SimpleNamespace(data=[])
        )
        self.app.run()
        self.app.text_input(key="rollno").set_value("MISSING")
        self.click("Delete")
        self.click("Confirm Delete")
        self.assertIn("changed or is unavailable", self.app.error[0].value)
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))

        self.table.delete.return_value.eq.return_value.execute.side_effect = (
            RuntimeError("network down")
        )
        self.click("Delete")
        self.click("Confirm Delete")
        self.assertIn("Delete failed: network down", self.app.error[0].value)
        self.assertFalse(any(b.label == "Confirm Delete" for b in self.app.button))

    def test_view_all_follows_server_capped_pages_in_roll_number_order(self):
        rows = [{"rollno": f"CS0{i}"} for i in range(5)]
        query = self.table.select.return_value.order.return_value
        query.range.return_value.execute.side_effect = [
            SimpleNamespace(data=rows[:2], count=5),
            SimpleNamespace(data=rows[2:4], count=None),
            SimpleNamespace(data=rows[4:], count=None),
        ]
        self.app.run()
        self.click("View All")
        self.assertEqual(self.app.dataframe[0].value.to_dict("records"), rows)
        self.assertEqual(self.app.caption[0].value, "Showing 5 record(s).")
        self.assertEqual(query.range.call_args_list, [call(0, 499), call(2, 501), call(4, 503)])

    def test_view_all_stops_on_repeated_pages_without_a_total(self):
        page = self.table.select.return_value.order.return_value.range.return_value
        page.execute.return_value = SimpleNamespace(data=[{"rollno": "CS01"}], count=None)
        self.app.run()
        self.click("View All")
        self.assertEqual(page.execute.call_count, 2)
        self.assertFalse(self.app.dataframe)
        self.assertIn("View failed", self.app.error[0].value)

    def test_view_all_does_not_present_an_incomplete_result(self):
        page = self.table.select.return_value.order.return_value.range.return_value
        page.execute.side_effect = [
            SimpleNamespace(data=[{"rollno": "CS01"}], count=2),
            SimpleNamespace(data=[], count=None),
        ]
        self.app.run()
        self.click("View All")
        self.assertFalse(self.app.dataframe)
        self.assertIn("View failed", self.app.error[0].value)

    def test_view_all_renders_full_width_below_button_bar_without_deprecation(self):
        rows = [
            dict(
                rollno="22CS001",
                name="Alice",
                dept="CSE",
                contact_no="9876543210",
                mailid="alice@example.invalid",
            )
        ]
        page = self.table.select.return_value.order.return_value.range.return_value
        page.execute.return_value = SimpleNamespace(data=rows, count=1)
        self.app.run()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.click("View All")

        self.assertEqual(len(self.app.dataframe), 1)
        self.assertEqual(self.app.dataframe[0].value.to_dict("records"), rows)
        self.assert_nothing_rendered_in_button_bar()
        self.assertFalse(
            any("use_container_width" in str(w.message) for w in caught),
            f"Unexpected use_container_width warning: {caught}",
        )

        page.execute.return_value = SimpleNamespace(data=[], count=0)
        self.click("View All")
        self.assertFalse(self.app.dataframe)
        self.assertIn("No records found", self.app.warning[0].value)
        self.assert_nothing_rendered_in_button_bar()
