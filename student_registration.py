import os
import streamlit as st
from supabase import create_client

# ---------------- Page Config ----------------
st.set_page_config(page_title="Student Registration", layout="wide")

# ---------------- Supabase Connection ----------------
# Load credentials from .streamlit/secrets.toml or environment variables.
def get_secret(key: str) -> str:
    try:
        value = st.secrets.get(key)
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.environ.get(key, "").strip()

SUPABASE_URL = get_secret("SUPABASE_URL")
SUPABASE_KEY = get_secret("SUPABASE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    st.error(
        "Missing Supabase configuration. Please set SUPABASE_URL and SUPABASE_KEY "
        "in .streamlit/secrets.toml (see .streamlit/secrets.toml.example) or as environment variables."
    )
    st.stop()

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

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

def clear_fields():
    st.session_state.rollno = ""
    st.session_state.name = ""
    st.session_state.dept = DEPARTMENTS[0]
    st.session_state.contact_no = ""
    st.session_state.mailid = ""

def queue_field_updates(fields: dict, level: str = None, message: str = None):
    st.session_state["_pending_fields"] = fields
    if level and message:
        st.session_state["_flash_message"] = (level, message)

# ---------------- UI ----------------
st.title("DBMS-B1 Student Registration Form")

flash_message = st.session_state.pop("_flash_message", None)
if flash_message:
    flash_level, flash_text = flash_message
    getattr(st, flash_level, st.info)(flash_text)

st.text_input("Roll No", key="rollno")
st.text_input("Name", key="name")
st.selectbox("Department", DEPARTMENTS, key="dept")
st.text_input("Contact Number", key="contact_no")
st.text_input("Email", key="mailid")

# ---------------- Buttons ----------------
col1, col2, col3, col4, col5, col6 = st.columns(6)

# Search
with col1:
    if st.button("Search"):
        rollno = st.session_state.rollno.strip()
        if not rollno:
            st.warning("Please enter Roll No.")
        else:
            found_student = None
            try:
                response = (
                    supabase.table("students")
                    .select("*")
                    .eq("rollno", rollno)
                    .execute()
                )
                if response.data:
                    found_student = response.data[0]
                else:
                    st.error("Student not found.")
            except Exception as e:
                st.error(f"Search failed: {e}")

            if found_student is not None:
                dept = (found_student.get("dept") or "").strip()
                if dept not in DEPARTMENTS:
                    dept = DEPARTMENTS[0]
                queue_field_updates(
                    {
                        "rollno": rollno,
                        "name": found_student.get("name") or "",
                        "dept": dept,
                        "contact_no": found_student.get("contact_no") or "",
                        "mailid": found_student.get("mailid") or "",
                    },
                    level="success",
                    message="Student found.",
                )
                st.rerun()

# Insert
with col2:
    if st.button("Insert"):
        rollno = st.session_state.rollno.strip()
        name = st.session_state.name.strip()
        dept = (st.session_state.dept or "").strip()
        contact_no = st.session_state.contact_no.strip()
        mailid = st.session_state.mailid.strip()

        if not all([rollno, name, dept, contact_no, mailid]):
            st.warning("Please fill all fields.")
        elif dept not in DEPARTMENTS:
            st.warning("Please select a valid department.")
        else:
            data = {
                "rollno": rollno,
                "name": name,
                "dept": dept,
                "contact_no": contact_no,
                "mailid": mailid,
            }

            try:
                supabase.table("students").insert(data).execute()
                st.success("Student inserted successfully.")
            except Exception as e:
                st.error(f"Insert failed: {e}")

# Update
with col3:
    if st.button("Update"):
        rollno = st.session_state.rollno.strip()
        name = st.session_state.name.strip()
        dept = (st.session_state.dept or "").strip()
        contact_no = st.session_state.contact_no.strip()
        mailid = st.session_state.mailid.strip()

        if not rollno:
            st.warning("Please enter Roll No.")
        elif not all([name, dept, contact_no, mailid]):
            st.warning("Please fill all fields.")
        elif dept not in DEPARTMENTS:
            st.warning("Please select a valid department.")
        else:
            data = {
                "name": name,
                "dept": dept,
                "contact_no": contact_no,
                "mailid": mailid,
            }

            try:
                response = (
                    supabase.table("students")
                    .update(data)
                    .eq("rollno", rollno)
                    .execute()
                )

                if response.data:
                    st.success("Student updated successfully.")
                else:
                    st.error("Roll Number not found.")
            except Exception as e:
                st.error(f"Update failed: {e}")

# Delete
with col4:
    if st.button("Delete"):
        rollno = st.session_state.rollno.strip()
        if not rollno:
            st.warning("Please enter Roll No.")
        else:
            deleted = False
            try:
                response = (
                    supabase.table("students")
                    .delete()
                    .eq("rollno", rollno)
                    .execute()
                )

                if response.data:
                    deleted = True
                else:
                    st.error("Roll Number not found.")
            except Exception as e:
                st.error(f"Delete failed: {e}")

            if deleted:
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
                st.rerun()

# View All
with col5:
    if st.button("View All"):
        try:
            response = (
                supabase.table("students")
                .select("*")
                .order("rollno")
                .execute()
            )

            if response.data:
                st.dataframe(response.data, use_container_width=True)
            else:
                st.warning("No records found.")
        except Exception as e:
            st.error(f"View failed: {e}")

# Clear
with col6:
    st.button("Clear", on_click=clear_fields)
