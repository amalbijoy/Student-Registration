import os
import re
import unicodedata

import streamlit as st
from supabase import create_client

# ---------------- Page Config ----------------
st.set_page_config(page_title="Student Registration", layout="wide")

# ---------------- Constants ----------------
DEPARTMENTS = [
    "CSE",
    "CSE (AI & ML)",
    "ECE",
    "EEE",
    "ME",
    "CE",
    "IT",
]

ROLLNO_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9/_.-]{0,49}")
CONTACT_ALLOWED_PATTERN = re.compile(
    r"\+?(?:(?:[0-9]+[ -]?)?\([0-9]+\)[ -]?)?[0-9]+(?:[ -][0-9]+)*"
)
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
TLD_PATTERN = re.compile(r"[A-Za-z]{2,}")


# ---------------- Helpers ----------------
def get_secret(key: str) -> str:
    try:
        value = st.secrets.get(key)
        if value is not None:
            stripped = str(value).strip()
            if stripped:
                return stripped
    except Exception:
        pass
    return os.environ.get(key, "").strip()


@st.cache_resource
def get_supabase_client(url: str, key: str):
    return create_client(url, key)


def fetch_all_students(client) -> list[dict]:
    """Read ordered pages even when the server caps responses below our page size."""
    page_size = 500
    records = []
    seen_rollnos = set()
    total = None
    while total is None or len(records) < total:
        start = len(records)
        table = client.table("students")
        query = table.select("*", count="exact") if start == 0 else table.select("*")
        page = query.order("rollno").range(start, start + page_size - 1).execute()
        if start == 0:
            total = getattr(page, "count", None)
        if not page.data:
            if total is not None and start < total:
                raise RuntimeError("Student list ended early. Please try again.")
            break
        # Offset pagination can repeat a row when the table changes mid-read.
        for row in page.data:
            if row["rollno"] in seen_rollnos:
                raise RuntimeError("Student list changed during loading. Please try again.")
            seen_rollnos.add(row["rollno"])
            records.append(row)
    return records


def to_field_str(value) -> str:
    return "" if value is None else str(value)


def validate_rollno(rollno: str) -> str | None:
    if not rollno:
        return "Please enter Roll No."
    if not ROLLNO_PATTERN.fullmatch(rollno):
        return (
            "Roll No must be 1–50 characters using letters, numbers, "
            "'/', '_', '.', or '-'."
        )
    return None


def validate_name(name: str) -> str | None:
    if not name:
        return "Please enter Name."
    if len(name) > 100:
        return "Name must be 100 characters or fewer."
    if not unicodedata.category(name[0]).startswith("L") or any(
        not (unicodedata.category(ch)[0] in ("L", "M") or ch in " .'’-")
        for ch in name
    ):
        return (
            "Name must be 1–100 characters starting with a letter and using "
            "only letters, spaces, periods, apostrophes, or hyphens."
        )
    return None


def validate_contact_no(contact_no: str) -> str | None:
    if not contact_no:
        return "Please enter Contact Number."
    digits = re.sub(r"\D", "", contact_no)
    if not CONTACT_ALLOWED_PATTERN.fullmatch(contact_no) or not (7 <= len(digits) <= 15):
        return (
            "Please enter a valid Contact Number "
            "(7–15 digits, optionally starting with '+')."
        )
    return None


def validate_email(mailid: str) -> str | None:
    if not mailid:
        return "Please enter Email."
    if len(mailid) > 254 or not EMAIL_PATTERN.fullmatch(mailid):
        return "Please enter a valid email address (e.g., student@example.com)."
    local_part, domain = mailid.rsplit("@", 1)
    labels = domain.split(".")
    if (
        len(local_part) > 64
        or local_part.startswith(".")
        or local_part.endswith(".")
        or ".." in local_part
        or any(
            not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
            for label in labels
        )
        or not TLD_PATTERN.fullmatch(labels[-1])
    ):
        return "Please enter a valid email address (e.g., student@example.com)."
    return None


def validate_student_fields(
    rollno: str,
    name: str,
    dept: str,
    contact_no: str,
    mailid: str,
    allowed_departments: list[str],
    *,
    require_valid_rollno: bool = True,
) -> list[str]:
    if require_valid_rollno:
        if not all([rollno, name, dept, contact_no, mailid]):
            return ["Please fill all fields."]
    else:
        if not rollno:
            return ["Please enter Roll No."]
        if not all([name, contact_no, mailid]) or (not dept and "" not in allowed_departments):
            return ["Please fill all fields."]

    errors = []
    if require_valid_rollno:
        rollno_error = validate_rollno(rollno)
        if rollno_error:
            errors.append(rollno_error)

    name_error = validate_name(name)
    if name_error:
        errors.append(name_error)

    if dept not in allowed_departments:
        errors.append("Please select a valid department.")

    contact_error = validate_contact_no(contact_no)
    if contact_error:
        errors.append(contact_error)

    email_error = validate_email(mailid)
    if email_error:
        errors.append(email_error)

    return errors


def format_validation_warning(errors: list[str]) -> str:
    if len(errors) == 1:
        return errors[0]
    return "Please fix the following issues:\n" + "\n".join(f"- {e}" for e in errors)


def check_form_owner(rollno, errors):
    # Only a fresh manual draft can be saved under an arbitrary roll number.
    if st.session_state.get("_form_rollno", rollno) != rollno:
        errors.append("Search for this Roll No again or use Clear to start a new form.")


def student_fields(row):
    # Keep NULLs and whitespace exactly as returned by the database.
    return {key: row.get(key) for key in ("name", "dept", "contact_no", "mailid")}


def student_snapshot(row):
    original = student_fields(row)
    # A reinsert can have identical text fields but a different identity.
    if "registration_id" in row:
        original["registration_id"] = row["registration_id"]
    return original


def remember_student(rollno, row):
    st.session_state["_form_rollno"] = rollno
    st.session_state["_original"] = student_snapshot(row)


def match_original(query, rollno, original):
    # Filter the write itself so an intervening change cannot slip past a read.
    query = query.eq("rollno", rollno)
    for key, value in original.items():
        query = query.is_(key, "null") if value is None else query.eq(key, value)
    return query


def update_student(client, rollno, data):
    original = st.session_state.get("_original")
    if original is None:
        # A manually typed form has no version to compare against yet.
        rows = client.table("students").select("*").eq("rollno", rollno).execute().data
        if not rows or rows[0].get("rollno") != rollno:
            return "error", "Roll Number not found."
        remember_student(rollno, rows[0])
        original = st.session_state["_original"]
        if student_fields(original) != data:
            return "warning", "Review the current record below. Click Update again to replace it."

    query = match_original(client.table("students").update(data), rollno, original)
    if not query.execute().data:
        return "error", (
            "The student record changed or is unavailable. Your edits are still here. "
            "Copy any edits you need, then Search again to reload the record."
        )
    remember_student(rollno, {**original, **data})
    return "success", "Student updated successfully."


def clear_fields():
    st.session_state.pop("_form_rollno", None)
    st.session_state.pop("_original", None)
    st.session_state.rollno = ""
    st.session_state.name = ""
    st.session_state.dept = DEPARTMENTS[0]
    st.session_state.contact_no = ""
    st.session_state.mailid = ""
    st.session_state.pop("_pending_delete", None)


def cancel_delete():
    st.session_state.pop("_pending_delete", None)
    st.session_state["_flash_message"] = ("info", "Deletion cancelled.")


def request_delete(client, rollno):
    st.session_state.pop("_pending_delete", None)
    if not rollno:
        return "warning", "Please enter Roll No."
    try:
        rows = client.table("students").select("*").eq("rollno", rollno).execute().data
    except Exception as e:
        return "error", f"Cannot load student for deletion: {e}"
    if not rows or len(rows) != 1 or rows[0].get("rollno") != rollno:
        return "error", "Roll Number not found."
    original = student_snapshot(rows[0])
    if (st.session_state.get("_form_rollno") == rollno
            and st.session_state.get("_original") != original):
        return "error", "The student record changed. Search again before deleting."
    st.session_state["_pending_delete"] = (rollno, original)


def confirm_delete(client, rollno: str):
    pending = st.session_state.pop("_pending_delete", None)
    if not pending or pending[0] != rollno or st.session_state.rollno.strip() != rollno:
        st.session_state["_flash_message"] = (
            "info",
            "Deletion cancelled because Roll No changed.",
        )
        return
    try:
        query = match_original(client.table("students").delete(), rollno, pending[1])
        response = query.execute()
        if response.data:
            st.session_state.pop("_form_rollno", None)
            st.session_state.pop("_original", None)
            queue_field_updates(
                {
                    "rollno": "",
                    "name": "",
                    "dept": DEPARTMENTS[0],
                    "contact_no": "",
                    "mailid": "",
                },
                level="success",
                message="Student deleted.",
            )
        else:
            st.session_state["_flash_message"] = (
                "error",
                "The student record changed or is unavailable. Search again before deleting.",
            )
    except Exception as e:
        st.session_state["_flash_message"] = ("error", f"Delete failed: {e}")


def queue_field_updates(
    fields: dict,
    level: str | None = None,
    message: str | None = None,
):
    st.session_state["_pending_fields"] = fields
    if level and message:
        st.session_state["_flash_message"] = (level, message)


def render_feedback(level: str, message: str):
    getattr(st, level, st.info)(message)


# ---------------- Supabase Connection ----------------
# Load credentials from .streamlit/secrets.toml or environment variables.
SUPABASE_URL = get_secret("SUPABASE_URL")
SUPABASE_KEY = get_secret("SUPABASE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    st.error(
        "Missing Supabase configuration. Please set SUPABASE_URL and SUPABASE_KEY "
        "in .streamlit/secrets.toml (see .streamlit/secrets.toml.example) or as environment variables."
    )
    st.stop()

try:
    supabase = get_supabase_client(SUPABASE_URL, SUPABASE_KEY)
except Exception as e:
    st.error(f"Failed to initialize Supabase client: {e}")
    st.stop()

# ---------------- Session State Defaults ----------------
st.session_state.setdefault("rollno", "")
st.session_state.setdefault("name", "")
st.session_state.setdefault("dept", DEPARTMENTS[0])
st.session_state.setdefault("contact_no", "")
st.session_state.setdefault("mailid", "")

# Apply any queued field updates BEFORE widgets are instantiated
pending_fields = st.session_state.pop("_pending_fields", None)
if pending_fields:
    for field_key, field_val in pending_fields.items():
        st.session_state[field_key] = field_val

# Preserve non-standard department values loaded from the database
current_dept = to_field_str(st.session_state.dept).strip()
dept_options = list(DEPARTMENTS)
original_student = st.session_state.get("_original")
if original_student is not None and not to_field_str(original_student["dept"]).strip():
    dept_options.append("")
if current_dept and current_dept not in dept_options:
    dept_options.append(current_dept)

# ---------------- UI ----------------
st.title("DBMS-B1 Student Registration Form")

st.text_input("Roll No", key="rollno")
st.text_input("Name", key="name")
st.selectbox("Department", dept_options, key="dept", format_func=lambda value: value or "Unassigned")
st.text_input("Contact Number", key="contact_no")
st.text_input("Email", key="mailid")

# ---------------- Buttons ----------------
feedback: tuple[str, str] | None = None
view_records: list[dict] | None = None

col1, col2, col3, col4, col5, col6 = st.columns(6)

# Search
with col1:
    if st.button("Search"):
        st.session_state.pop("_pending_delete", None)
        st.session_state["_form_rollno"] = None
        st.session_state.pop("_original", None)
        rollno = st.session_state.rollno.strip()
        if not rollno:
            feedback = ("warning", "Please enter Roll No.")
        else:
            found_student = None
            try:
                response = (
                    supabase.table("students")
                    .select("*")
                    .eq("rollno", rollno)
                    .execute()
                )
                if response.data and to_field_str(response.data[0].get("rollno")).strip() == rollno:
                    found_student = response.data[0]
                else:
                    feedback = ("error", "Student not found.")
            except Exception as e:
                feedback = ("error", f"Search failed: {e}")

            if found_student is not None:
                remember_student(rollno, found_student)
                raw_dept = to_field_str(found_student.get("dept")).strip()
                if raw_dept:
                    dept = raw_dept
                    if raw_dept not in DEPARTMENTS:
                        level = "warning"
                        message = (
                            f"Student found. Department '{raw_dept}' is not in the "
                            "standard list and was preserved."
                        )
                    else:
                        level = "success"
                        message = "Student found."
                else:
                    dept = ""
                    level = "warning"
                    message = (
                        "Student found. Department was empty in the database. "
                        "Leave it unassigned or select a department."
                    )

                queue_field_updates(
                    {
                        "rollno": rollno,
                        "name": to_field_str(found_student.get("name")),
                        "dept": dept,
                        "contact_no": to_field_str(found_student.get("contact_no")),
                        "mailid": to_field_str(found_student.get("mailid")),
                    },
                    level=level,
                    message=message,
                )
                st.rerun()

# Insert
with col2:
    if st.button("Insert"):
        st.session_state.pop("_pending_delete", None)
        rollno = st.session_state.rollno.strip()
        name = st.session_state.name.strip()
        dept = to_field_str(st.session_state.dept).strip()
        contact_no = st.session_state.contact_no.strip()
        mailid = st.session_state.mailid.strip()

        errors = validate_student_fields(
            rollno,
            name,
            dept,
            contact_no,
            mailid,
            DEPARTMENTS,
            require_valid_rollno=True,
        )
        check_form_owner(rollno, errors)
        if errors:
            feedback = ("warning", format_validation_warning(errors))
        else:
            data = {
                "rollno": rollno,
                "name": name,
                "dept": dept,
                "contact_no": contact_no,
                "mailid": mailid,
            }

            try:
                rows = supabase.table("students").insert(data).execute().data
                if (isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict)
                        and all(rows[0].get(key) == value for key, value in data.items())):
                    remember_student(rollno, rows[0])
                    feedback = ("success", "Student inserted successfully.")
                else:
                    # The write might have committed. Keep the draft but do not
                    # treat it as a saved record or blindly retry the insert.
                    st.session_state["_form_rollno"] = None
                    st.session_state.pop("_original", None)
                    feedback = (
                        "warning",
                        "Could not confirm the insert. Your draft is still here. "
                        "Copy any edits you need, then Search for this Roll No before retrying.",
                    )
            except Exception as e:
                if getattr(e, "code", None) == "23505":
                    feedback = ("error", "A student with this Roll No already exists.")
                else:
                    feedback = ("error", f"Insert failed: {e}")

# Update
with col3:
    if st.button("Update"):
        st.session_state.pop("_pending_delete", None)
        rollno = st.session_state.rollno.strip()
        name = st.session_state.name.strip()
        dept = to_field_str(st.session_state.dept).strip()
        contact_no = st.session_state.contact_no.strip()
        mailid = st.session_state.mailid.strip()

        errors = validate_student_fields(
            rollno,
            name,
            dept,
            contact_no,
            mailid,
            dept_options,
            require_valid_rollno=False,
        )
        check_form_owner(rollno, errors)
        if errors:
            feedback = ("warning", format_validation_warning(errors))
        else:
            data = {
                "name": name,
                "dept": dept,
                "contact_no": contact_no,
                "mailid": mailid,
            }

            if not dept:
                # Keep NULL, an empty string or legacy whitespace exactly as stored.
                data.pop("dept")
            try:
                feedback = update_student(supabase, rollno, data)
                if feedback[0] == "warning":
                    view_records = [{"rollno": rollno, **st.session_state["_original"]}]
            except Exception as e:
                feedback = ("error", f"Update failed: {e}")

# Delete (step 1: request confirmation)
with col4:
    if st.button("Delete"):
        feedback = request_delete(supabase, st.session_state.rollno.strip())

# View All
with col5:
    if st.button("View All"):
        st.session_state.pop("_pending_delete", None)
        try:
            records = fetch_all_students(supabase)
            if records:
                view_records = records
            else:
                feedback = ("warning", "No records found.")
        except Exception as e:
            feedback = ("error", f"View failed: {e}")

# Clear
with col6:
    st.button("Clear", on_click=clear_fields)

# ---------------- Full-width Confirmation, Feedback & Records ----------------
current_rollno = st.session_state.rollno.strip()
pending_delete = st.session_state.get("_pending_delete")
if pending_delete and pending_delete[0] != current_rollno:
    st.session_state.pop("_pending_delete", None)
    pending_delete = None

# Delete (step 2: confirm or cancel)
if pending_delete:
    st.warning(
        f"Confirm deletion of Roll No '{current_rollno}'? This action cannot be undone."
    )
    st.dataframe([student_fields(pending_delete[1])], width="stretch", hide_index=True)
    confirm_col, cancel_col, _ = st.columns([1, 1, 4])
    with confirm_col:
        st.button(
            "Confirm Delete",
            type="primary",
            on_click=confirm_delete,
            args=(supabase, current_rollno),
        )
    with cancel_col:
        st.button("Cancel", on_click=cancel_delete)

flash_message = st.session_state.pop("_flash_message", None)
if feedback is None and flash_message:
    feedback = flash_message
if feedback:
    render_feedback(*feedback)

if view_records is not None:
    st.caption(f"Showing {len(view_records)} record(s).")
    st.dataframe(view_records, width="stretch", hide_index=True)
