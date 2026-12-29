# Student Registration

A Streamlit form for a database lab. Search by roll number, insert, update or delete a record (with two-step delete confirmation), view all records or clear the form. The app validates Roll No, name, contact number, and email format, preserves non-standard department values loaded from the database on search/update, and uses Supabase for storage.

After a successful search, insert or update, edits belong to that roll number. To switch students, use **Search** to load another record or **Clear** to start a fresh entry. If a lookup fails, retry it or clear the form before saving. Contact numbers can include a leading plus, one parenthesized area code, and single spaces or hyphens between groups of digits.

**Insert** confirms the save only when the database returns one matching student. If confirmation is missing, the write may still have succeeded. The form keeps your draft and pauses further saves. Copy your edits and search for that roll number before retrying.

A blank department stays unassigned when you edit other fields. To assign one, select it explicitly. Names can include straight or typographic apostrophes.

An update checks the original name, department, phone and email in the same database operation. If someone else changed the record, the form keeps your draft. Copy the edits you want to retain before searching again. When updating a manually entered record without a prior search, review the existing values and click **Update** again if they differ. The check works with the existing text columns.

**Delete** loads the current record for review. **Confirm Delete** checks the roll number and all four displayed fields in the deletion itself. If the record changes or disappears, the form keeps your draft and asks you to search again.

## Local setup

Use a dedicated test project and fictional data. The app has no login screen. Restrict database access with policies appropriate for your test environment before using it.

1. Use Python 3.12 and install the dependencies with `python -m pip install -r requirements.txt`.
2. Create a `students` table in your Supabase test database. Use text columns named `rollno` (primary key), `name`, `dept`, `contact_no` and `mailid`.
3. Copy [the example](.streamlit/secrets.toml.example) to `.streamlit/secrets.toml` and set the project URL and publishable or anonymous key. Alternatively, set the `SUPABASE_URL` and `SUPABASE_KEY` environment variables. Keep credentials out of Git.
4. Start the app from the project root with `python -m streamlit run student_registration.py`.

To distinguish even a deleted and reinserted row with identical details, include a generated identity in the test database. For an existing table, run this once in the Supabase SQL editor.

```sql
alter table public.students add column registration_id bigint generated always as identity unique;
```

The form automatically includes this identity in update and delete conditions when present. With only the five original columns, two records with identical values are indistinguishable.

## Tests

Run `python -m unittest discover -s tests -v`. The tests use Streamlit's app testing interface with a simulated Supabase client. They require no live database or credentials.

## License

[GNU General Public License v3.0](LICENSE)
