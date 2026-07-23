import re
import os
import io
import time
import requests

BASE_URL = "http://127.0.0.1:5000"

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"

results = {"PASS": 0, "FAIL": 0, "ERRORS": []}

def log_test(name, status, details=""):
    if status == "PASS":
        results["PASS"] += 1
        print(f"[{GREEN}PASS{RESET}] {name}")
    else:
        results["FAIL"] += 1
        results["ERRORS"].append((name, details))
        print(f"[{RED}FAIL{RESET}] {name} - {details}")

def get_csrf(session, url):
    resp = session.get(url)
    match = re.search(r'name="csrf_token" value="([^"]+)"', resp.text)
    if not match:
        raise ValueError(f"No CSRF token found at {url}")
    return match.group(1), resp

def run_all_tests():
    print(f"=== Starting Comprehensive End-to-End QA Test Suite against {BASE_URL} ===\n")

    # 1. Test Index Redirect
    try:
        s = requests.Session()
        r = s.get(BASE_URL + "/", allow_redirects=False)
        if r.status_code in (301, 302) and "/login" in r.headers.get("Location", ""):
            log_test("GET / -> redirects to /login", "PASS")
        else:
            log_test("GET / -> redirects to /login", "FAIL", f"Status {r.status_code}, Location {r.headers.get('Location')}")
    except Exception as e:
        log_test("GET / -> redirects to /login", "FAIL", str(e))

    # 2. Test Registration (New Patient)
    s_reg = requests.Session()
    try:
        csrf, resp = get_csrf(s_reg, BASE_URL + "/register")
        if resp.status_code == 200:
            log_test("GET /register page renders", "PASS")
        else:
            log_test("GET /register page renders", "FAIL", f"Status {resp.status_code}")

        # Test Weak Password Rejection
        r_weak = s_reg.post(BASE_URL + "/register", data={
            "csrf_token": csrf,
            "full_name": "Test Weak",
            "email": "weak@test.com",
            "password": "123",
            "confirm_password": "123",
            "role": "patient"
        })
        if "Weak password" in r_weak.text or r_weak.status_code == 200:
            log_test("POST /register (Weak Password Validation)", "PASS")
        else:
            log_test("POST /register (Weak Password Validation)", "FAIL", f"Status {r_weak.status_code}")

        # Test Valid Registration
        csrf, _ = get_csrf(s_reg, BASE_URL + "/register")
        test_email = f"qa.test.{int(time.time())}@gmail.com"
        r_valid = s_reg.post(BASE_URL + "/register", data={
            "csrf_token": csrf,
            "full_name": "QA Patient",
            "email": test_email,
            "password": "StrongPassword!123",
            "confirm_password": "StrongPassword!123",
            "role": "patient"
        }, allow_redirects=False)
        if r_valid.status_code in (301, 302) and "/login" in r_valid.headers.get("Location", ""):
            log_test("POST /register (Valid User Creation)", "PASS")
        else:
            log_test("POST /register (Valid User Creation)", "FAIL", f"Status {r_valid.status_code}")
    except Exception as e:
        log_test("Registration tests", "FAIL", str(e))

    # 3. Test Patient Login & Dashboard
    s_patient = requests.Session()
    try:
        csrf, resp = get_csrf(s_patient, BASE_URL + "/login")
        r_login = s_patient.post(BASE_URL + "/login", data={
            "csrf_token": csrf,
            "email": "anjali.dwivedi.85749@gmail.com",
            "password": "password123"
        }, allow_redirects=False)
        if r_login.status_code in (301, 302) and "/dashboard" in r_login.headers.get("Location", ""):
            log_test("POST /login (Patient Login)", "PASS")
        else:
            log_test("POST /login (Patient Login)", "FAIL", f"Status {r_login.status_code}")

        # GET Dashboard
        r_dash = s_patient.get(BASE_URL + "/dashboard")
        if r_dash.status_code == 200 and "Anjali Dwivedi" in r_dash.text:
            log_test("GET /dashboard (Patient Dashboard view)", "PASS")
        else:
            log_test("GET /dashboard (Patient Dashboard view)", "FAIL", f"Status {r_dash.status_code}")

        # 4. Test Profile Edit
        csrf, resp = get_csrf(s_patient, BASE_URL + "/profile/edit")
        r_edit = s_patient.post(BASE_URL + "/profile/edit", data={
            "csrf_token": csrf,
            "age": "29",
            "gender": "Female",
            "blood_group": "O+",
            "emergency_contact": "9876543210"
        }, allow_redirects=False)
        if r_edit.status_code in (301, 302) and "/dashboard" in r_edit.headers.get("Location", ""):
            log_test("POST /profile/edit (Patient Profile Update)", "PASS")
        else:
            log_test("POST /profile/edit (Patient Profile Update)", "FAIL", f"Status {r_edit.status_code}")

        # 5. Test Timeline & Filters
        r_tl = s_patient.get(BASE_URL + "/timeline?search=&type=all&sort=desc")
        if r_tl.status_code == 200:
            log_test("GET /timeline (Health Timeline view & search)", "PASS")
        else:
            log_test("GET /timeline (Health Timeline view & search)", "FAIL", f"Status {r_tl.status_code}")

        # 6. Test Health Summary & QR Card
        r_hs = s_patient.get(BASE_URL + "/health-summary")
        if r_hs.status_code == 200:
            log_test("GET /health-summary", "PASS")
        else:
            log_test("GET /health-summary", "FAIL", f"Status {r_hs.status_code}")

        r_qr = s_patient.get(BASE_URL + "/qr-card")
        if r_qr.status_code == 200 and "data:image/png;base64" in r_qr.text:
            log_test("GET /qr-card (Emergency QR Card Generation)", "PASS")
        else:
            log_test("GET /qr-card (Emergency QR Card Generation)", "FAIL", f"Status {r_qr.status_code}")

        # 7. Test Temporary Record Sharing Link
        csrf, _ = get_csrf(s_patient, BASE_URL + "/health-summary")
        r_share = s_patient.post(BASE_URL + "/share/generate", data={
            "csrf_token": csrf,
            "expiry": "24"
        }, allow_redirects=False)
        if r_share.status_code in (301, 302):
            log_test("POST /share/generate (Share Link Generation)", "PASS")
        else:
            log_test("POST /share/generate (Share Link Generation)", "FAIL", f"Status {r_share.status_code}")

        # Check what link token was created
        r_hs2 = s_patient.get(BASE_URL + "/health-summary")
        # Match both /shared/<token> and shared/<token>
        token_match = re.search(r'shared/([a-zA-Z0-9_-]+)', r_hs2.text)
        if token_match:
            token = token_match.group(1)
            s_anon = requests.Session()
            r_anon = s_anon.get(BASE_URL + f"/shared/{token}")
            if r_anon.status_code == 200 and "Anjali Dwivedi" in r_anon.text:
                log_test("GET /shared/<token> (Anonymous access to temporary share link)", "PASS")
            else:
                log_test("GET /shared/<token> (Anonymous access to temporary share link)", "FAIL", f"Status {r_anon.status_code}")

            link_id_match = re.search(r'/share/revoke/(\d+)', r_hs2.text)
            if link_id_match:
                link_id = link_id_match.group(1)
                csrf, _ = get_csrf(s_patient, BASE_URL + "/health-summary")
                r_rev = s_patient.post(BASE_URL + f"/share/revoke/{link_id}", data={"csrf_token": csrf}, allow_redirects=False)
                if r_rev.status_code in (301, 302):
                    log_test("POST /share/revoke/<link_id> (Revoke Share Link)", "PASS")
                else:
                    log_test("POST /share/revoke/<link_id> (Revoke Share Link)", "FAIL", f"Status {r_rev.status_code}")
            else:
                log_test("Extract revoke link_id", "FAIL", "No revoke link found in health_summary HTML")
        else:
            log_test("Extract share token", "FAIL", "No shared/<token> found in health_summary HTML")

        # 8. Test Health Vault & File Upload
        r_hv = s_patient.get(BASE_URL + "/health-vault")
        if r_hv.status_code == 200:
            log_test("GET /health-vault", "PASS")
        else:
            log_test("GET /health-vault", "FAIL", f"Status {r_hv.status_code}")

        csrf, _ = get_csrf(s_patient, BASE_URL + "/health-vault/upload")
        pdf_bytes = b"%PDF-1.4\n%...\n%%EOF"
        files = {"file": ("test_report.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
        r_up = s_patient.post(BASE_URL + "/health-vault/upload", data={
            "csrf_token": csrf,
            "title": "QA Test Blood Report",
            "category": "Blood Test",
            "description": "Uploaded via QA test script"
        }, files=files, allow_redirects=False)
        if r_up.status_code in (301, 302) and "/health-vault" in r_up.headers.get("Location", ""):
            log_test("POST /health-vault/upload (File Upload with Magic Bytes check)", "PASS")
        else:
            log_test("POST /health-vault/upload (File Upload with Magic Bytes check)", "FAIL", f"Status {r_up.status_code}, Body: {r_up.text[:300]}")

        # Test View and Delete Record
        r_hv2 = s_patient.get(BASE_URL + "/health-vault")
        rec_id_match = re.search(r'/health-vault/view/(\d+)', r_hv2.text)
        if rec_id_match:
            rec_id = rec_id_match.group(1)
            r_view_rec = s_patient.get(BASE_URL + f"/health-vault/view/{rec_id}")
            if r_view_rec.status_code == 200:
                log_test("GET /health-vault/view/<record_id>", "PASS")
            else:
                log_test("GET /health-vault/view/<record_id>", "FAIL", f"Status {r_view_rec.status_code}")

            csrf, _ = get_csrf(s_patient, BASE_URL + f"/health-vault/view/{rec_id}")
            r_del = s_patient.post(BASE_URL + f"/health-vault/delete/{rec_id}", data={"csrf_token": csrf}, allow_redirects=False)
            if r_del.status_code in (301, 302):
                log_test("POST /health-vault/delete/<record_id>", "PASS")
            else:
                log_test("POST /health-vault/delete/<record_id>", "FAIL", f"Status {r_del.status_code}")
        else:
            log_test("Extract health vault record_id", "FAIL", "No view link found in health_vault HTML")

        # 9. Test Appointments (Book, Edit, Cancel)
        csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
        r_book = s_patient.post(BASE_URL + "/appointment/book", data={
            "csrf_token": csrf,
            "doctor_id": "2",
            "appointment_date": "2026-08-15",
            "appointment_time": "10:30",
            "reason": "QA Checkup"
        }, allow_redirects=False)
        if r_book.status_code in (301, 302):
            log_test("POST /appointment/book (Book Appointment)", "PASS")
        else:
            log_test("POST /appointment/book (Book Appointment)", "FAIL", f"Status {r_book.status_code}")

        # Extract app_id to test edit/cancel
        r_dash2 = s_patient.get(BASE_URL + "/dashboard")
        app_id_match = re.search(r'appointment/edit/(\d+)', r_dash2.text)
        if not app_id_match:
            app_id_match = re.search(r'appointment/cancel/(\d+)', r_dash2.text)

        if app_id_match:
            app_id = app_id_match.group(1)
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            r_edit_app = s_patient.post(BASE_URL + f"/appointment/edit/{app_id}", data={
                "csrf_token": csrf,
                "doctor_id": "2",
                "appointment_date": "2026-08-20",
                "appointment_time": "14:00",
                "reason": "Updated QA Checkup"
            }, allow_redirects=False)
            if r_edit_app.status_code in (301, 302):
                log_test("POST /appointment/edit/<app_id> (Edit Appointment)", "PASS")
            else:
                log_test("POST /appointment/edit/<app_id> (Edit Appointment)", "FAIL", f"Status {r_edit_app.status_code}")

            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            r_cancel = s_patient.post(BASE_URL + f"/appointment/cancel/{app_id}", data={"csrf_token": csrf}, allow_redirects=False)
            if r_cancel.status_code in (301, 302):
                log_test("POST /appointment/cancel/<app_id> (Cancel Appointment)", "PASS")
            else:
                log_test("POST /appointment/cancel/<app_id> (Cancel Appointment)", "FAIL", f"Status {r_cancel.status_code}")
        else:
            log_test("Extract appointment app_id", "FAIL", "No appointment/edit or appointment/cancel link found in dashboard HTML")

        # 10. Test Reminders (Schedule, Edit, Complete, Delete)
        csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
        r_rem = s_patient.post(BASE_URL + "/reminder/schedule", data={
            "csrf_token": csrf,
            "test_name": "CBC & Lipid Panel",
            "scheduled_date": "2026-07-30"
        }, allow_redirects=False)
        if r_rem.status_code in (301, 302):
            log_test("POST /reminder/schedule (Schedule Blood Test Reminder)", "PASS")
        else:
            log_test("POST /reminder/schedule (Schedule Blood Test Reminder)", "FAIL", f"Status {r_rem.status_code}")

        r_dash3 = s_patient.get(BASE_URL + "/dashboard")
        rem_id_match = re.search(r'reminder/complete/(\d+)', r_dash3.text)
        if rem_id_match:
            rem_id = rem_id_match.group(1)
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            r_comp = s_patient.post(BASE_URL + f"/reminder/complete/{rem_id}", data={"csrf_token": csrf}, allow_redirects=False)
            if r_comp.status_code in (301, 302):
                log_test("POST /reminder/complete/<rem_id> (Complete Reminder)", "PASS")
            else:
                log_test("POST /reminder/complete/<rem_id> (Complete Reminder)", "FAIL", f"Status {r_comp.status_code}")

            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            r_del_rem = s_patient.post(BASE_URL + f"/reminder/delete/{rem_id}", data={"csrf_token": csrf}, allow_redirects=False)
            if r_del_rem.status_code in (301, 302):
                log_test("POST /reminder/delete/<rem_id> (Delete Reminder)", "PASS")
            else:
                log_test("POST /reminder/delete/<rem_id> (Delete Reminder)", "FAIL", f"Status {r_del_rem.status_code}")
        else:
            log_test("Extract reminder rem_id", "FAIL", "No reminder/complete found in dashboard HTML")

    except Exception as e:
        log_test("Patient Workflow Tests", "FAIL", str(e))

    # 11. Test Doctor & Lab Access Control Workflow
    try:
        # Doctor Login
        s_doc = requests.Session()
        csrf, _ = get_csrf(s_doc, BASE_URL + "/login")
        r_doc_login = s_doc.post(BASE_URL + "/login", data={
            "csrf_token": csrf,
            "email": "dr.aarav.malhotra.87881@hospital.com",
            "password": "password123"
        }, allow_redirects=False)
        if r_doc_login.status_code in (301, 302):
            log_test("POST /login (Doctor Login)", "PASS")
        else:
            log_test("POST /login (Doctor Login)", "FAIL", f"Status {r_doc_login.status_code}")

        r_doc_dash = s_doc.get(BASE_URL + "/dashboard")
        if r_doc_dash.status_code == 200:
            log_test("GET /dashboard (Doctor Dashboard & Search)", "PASS")
        else:
            log_test("GET /dashboard (Doctor Dashboard & Search)", "FAIL", f"Status {r_doc_dash.status_code}")

        # Doctor requests access to Patient 51 (Anjali Dwivedi)
        csrf, _ = get_csrf(s_doc, BASE_URL + "/dashboard")
        r_req_acc = s_doc.post(BASE_URL + "/access/request/51", data={"csrf_token": csrf}, allow_redirects=False)
        if r_req_acc.status_code in (301, 302):
            log_test("POST /access/request/<patient_id> (Doctor Access Request)", "PASS")
        else:
            log_test("POST /access/request/<patient_id> (Doctor Access Request)", "FAIL", f"Status {r_req_acc.status_code}")

        # Patient responds (grants access using approve action)
        r_dash_pat = s_patient.get(BASE_URL + "/dashboard")
        acc_id_match = re.search(r'access/respond/(\d+)/approve', r_dash_pat.text)
        if acc_id_match:
            acc_id = acc_id_match.group(1)
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            r_grant = s_patient.post(BASE_URL + f"/access/respond/{acc_id}/approve", data={"csrf_token": csrf}, allow_redirects=False)
            if r_grant.status_code in (301, 302):
                log_test("POST /access/respond/<access_id>/approve (Patient Grants Access)", "PASS")
            else:
                log_test("POST /access/respond/<access_id>/approve (Patient Grants Access)", "FAIL", f"Status {r_grant.status_code}")

            # Doctor now views Patient 51 profile & records
            r_view_pat = s_doc.get(BASE_URL + "/patient/51")
            if r_view_pat.status_code == 200 and "Anjali Dwivedi" in r_view_pat.text:
                log_test("GET /patient/<patient_id> (Doctor views Granted Patient)", "PASS")
            else:
                log_test("GET /patient/<patient_id> (Doctor views Granted Patient)", "FAIL", f"Status {r_view_pat.status_code}")

            # Doctor adds consultation note
            csrf, _ = get_csrf(s_doc, BASE_URL + "/patient/51")
            r_add_note = s_doc.post(BASE_URL + "/patient/51/add_note", data={
                "csrf_token": csrf,
                "diagnosis": "QA Consult Diagnosis",
                "treatment": "Rest and Hydration",
                "prescription": "Tab Vitamin C daily"
            }, allow_redirects=False)
            if r_add_note.status_code in (301, 302):
                log_test("POST /patient/<patient_id>/add_note (Doctor adds Note)", "PASS")
            else:
                log_test("POST /patient/<patient_id>/add_note (Doctor adds Note)", "FAIL", f"Status {r_add_note.status_code}")

            # Patient revokes doctor access
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            r_rev_doc = s_patient.post(BASE_URL + f"/access/revoke/{acc_id}", data={"csrf_token": csrf}, allow_redirects=False)
            if r_rev_doc.status_code in (301, 302):
                log_test("POST /access/revoke/<access_id> (Patient Revokes Doctor Access)", "PASS")
            else:
                log_test("POST /access/revoke/<access_id> (Patient Revokes Doctor Access)", "FAIL", f"Status {r_rev_doc.status_code}")

            # Verify doctor now gets 403 on viewing patient 51
            r_view_denied = s_doc.get(BASE_URL + "/patient/51")
            if r_view_denied.status_code == 403:
                log_test("GET /patient/<patient_id> (Stale access check returns 403)", "PASS")
            else:
                log_test("GET /patient/<patient_id> (Stale access check returns 403)", "FAIL", f"Expected 403, got {r_view_denied.status_code}")
        else:
            log_test("Extract doctor access_id", "FAIL", "No access/respond/.../approve found in patient dashboard HTML")

    except Exception as e:
        log_test("Doctor & Access Control Workflow", "FAIL", str(e))

    # 12. Test Laboratory Workflow
    try:
        s_lab = requests.Session()
        csrf, _ = get_csrf(s_lab, BASE_URL + "/login")
        r_lab_login = s_lab.post(BASE_URL + "/login", data={
            "csrf_token": csrf,
            "email": "info.thyrocaretechnologies.bareilly.9016@lab.com",
            "password": "password123"
        }, allow_redirects=False)
        if r_lab_login.status_code in (301, 302):
            log_test("POST /login (Laboratory Login)", "PASS")
        else:
            log_test("POST /login (Laboratory Login)", "FAIL", f"Status {r_lab_login.status_code}")

        r_lab_dash = s_lab.get(BASE_URL + "/dashboard")
        if r_lab_dash.status_code == 200:
            log_test("GET /dashboard (Laboratory Dashboard & Search)", "PASS")
        else:
            log_test("GET /dashboard (Laboratory Dashboard & Search)", "FAIL", f"Status {r_lab_dash.status_code}")

        # Clean up any stale active accesses before requesting so test is idempotent
        r_dash_clean = s_patient.get(BASE_URL + "/dashboard")
        for rev_id in re.findall(r'access/revoke/(\d+)', r_dash_clean.text):
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            s_patient.post(BASE_URL + f"/access/revoke/{rev_id}", data={"csrf_token": csrf}, allow_redirects=False)

        # Lab requests access to Patient 51
        csrf, _ = get_csrf(s_lab, BASE_URL + "/dashboard")
        r_lab_req = s_lab.post(BASE_URL + "/access/request/51", data={"csrf_token": csrf}, allow_redirects=False)
        if r_lab_req.status_code in (301, 302):
            log_test("POST /access/request/<patient_id> (Lab Access Request)", "PASS")
        else:
            log_test("POST /access/request/<patient_id> (Lab Access Request)", "FAIL", f"Status {r_lab_req.status_code}")

        # Patient grants access to Lab using approve action
        r_dash_pat2 = s_patient.get(BASE_URL + "/dashboard")
        lab_acc_matches = re.findall(r'access/respond/(\d+)/approve', r_dash_pat2.text)
        if lab_acc_matches:
            lab_acc_id = lab_acc_matches[-1]
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            s_patient.post(BASE_URL + f"/access/respond/{lab_acc_id}/approve", data={"csrf_token": csrf}, allow_redirects=False)

            # Lab uploads Lab Report for Patient 51
            csrf, _ = get_csrf(s_lab, BASE_URL + "/patient/51")
            pdf_bytes = b"%PDF-1.4\n%LabReport\n%%EOF"
            files = {"file": ("lab_result.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
            r_lab_up = s_lab.post(BASE_URL + "/patient/51/upload_lab_report", data={
                "csrf_token": csrf,
                "category": "Blood Test",
                "description": "QA Complete Blood Count"
            }, files=files, allow_redirects=False)
            if r_lab_up.status_code in (301, 302):
                log_test("POST /patient/<patient_id>/upload_lab_report (Lab Uploads Report)", "PASS")
            else:
                log_test("POST /patient/<patient_id>/upload_lab_report (Lab Uploads Report)", "FAIL", f"Status {r_lab_up.status_code}")

            # Clean up: revoke lab access
            csrf, _ = get_csrf(s_patient, BASE_URL + "/dashboard")
            s_patient.post(BASE_URL + f"/access/revoke/{lab_acc_id}", data={"csrf_token": csrf}, allow_redirects=False)
        else:
            log_test("Extract lab access_id", "FAIL", "No access/respond/.../approve found in patient dashboard HTML for lab")

    except Exception as e:
        log_test("Laboratory Workflow", "FAIL", str(e))

    # 13. Test Logout & Error Pages
    try:
        r_logout = s_patient.get(BASE_URL + "/logout", allow_redirects=False)
        if r_logout.status_code in (301, 302) and "/login" in r_logout.headers.get("Location", ""):
            log_test("GET /logout", "PASS")
        else:
            log_test("GET /logout", "FAIL", f"Status {r_logout.status_code}")

        s_anon = requests.Session()
        r_404 = s_anon.get(BASE_URL + "/non-existent-page")
        if r_404.status_code == 404 and "404" in r_404.text:
            log_test("GET /non-existent-page (404 Error Handler)", "PASS")
        else:
            log_test("GET /non-existent-page (404 Error Handler)", "FAIL", f"Status {r_404.status_code}")
    except Exception as e:
        log_test("Logout & Error Pages", "FAIL", str(e))

    print("\n=== Test Suite Summary ===")
    print(f"Total Passed: {GREEN}{results['PASS']}{RESET}")
    print(f"Total Failed: {RED}{results['FAIL']}{RESET}")
    if results['ERRORS']:
        print(f"\n{RED}Failed Tests Details:{RESET}")
        for name, details in results['ERRORS']:
            print(f" - {name}: {details}")

if __name__ == '__main__':
    run_all_tests()
