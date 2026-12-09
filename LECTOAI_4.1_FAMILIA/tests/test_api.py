import io
import json
import tempfile
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


class ApiClient:
    def __init__(self):
        self.cookies = {}
        self.csrf = None

    def call(self, path, method="GET", data=None, raw=False, csrf=True):
        body = json.dumps(data or {}).encode("utf-8") if method in ("POST", "PUT", "PATCH", "DELETE") else b""
        environ = {
            "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": "application/json",
            "wsgi.input": io.BytesIO(body), "wsgi.url_scheme": "http", "HTTP_HOST": "localhost",
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_COOKIE": "; ".join(f"{k}={v}" for k, v in self.cookies.items()),
        }
        if csrf and self.csrf:
            environ["HTTP_X_CSRF_TOKEN"] = self.csrf
        captured = {}
        def start_response(status, headers):
            captured["status"] = int(status.split()[0]); captured["headers"] = headers
        response = b"".join(server.app(environ, start_response))
        for name, value in captured.get("headers", []):
            if name.lower() == "set-cookie":
                parsed = SimpleCookie(); parsed.load(value)
                for key, morsel in parsed.items():
                    if morsel["max-age"] == "0": self.cookies.pop(key, None)
                    else: self.cookies[key] = morsel.value
        if raw:
            payload = response
        else:
            payload = json.loads(response.decode("utf-8")) if response else {}
            if "csrfToken" in payload: self.csrf = payload["csrfToken"]
        return captured.get("status"), payload, captured.get("headers", [])

    def init_csrf(self):
        status, payload, _ = self.call("/api/csrf")
        assert status == 200
        self.csrf = payload["csrfToken"]


class ApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.DATA_DIR = Path(self.tmp.name)
        server.DB_PATH = Path(self.tmp.name) / "test.sqlite3"
        server.LOGIN_FAILURES.clear()
        server.init_db()
        self.parent = ApiClient(); self.parent.init_csrf()
        self.student = ApiClient(); self.student.init_csrf()

    def tearDown(self):
        self.tmp.cleanup()

    def register_parent_and_child(self):
        status, registered, _ = self.parent.call("/api/auth/register", "POST", {
            "guardianName": "María Pérez", "email": "maria@example.com", "password": "ClaveSegura2026!"
        })
        self.assertEqual(status, 201)
        status, created, _ = self.parent.call("/api/children", "POST", {
            "name": "Sofi", "age": 8, "grade": "3ro de primaria", "guardianConsent": True
        })
        self.assertEqual(status, 201)
        return created["child"]

    def student_login(self, child):
        status, result, _ = self.student.call("/api/student/login", "POST", {"name": child["name"]})
        self.assertEqual(status, 200)
        self.assertEqual(result["role"], "student")
        return result

    def complete_level(self, skill_id, level):
        status, started, _ = self.student.call(f"/api/activities/{skill_id}/start", "POST", {"level": level})
        self.assertEqual(status, 201)
        activity_id = started["activitySessionId"]
        for question in server.QUESTION_BANK[skill_id][level]:
            status, result, _ = self.student.call(f"/api/activity-sessions/{activity_id}/answer", "POST", {
                "questionId": question["id"], "answer": question["answer"]
            })
            self.assertEqual(status, 200, (question["id"], result))
            self.assertTrue(result["correct"], (question["id"], result))
        status, finished, _ = self.student.call(f"/api/activity-sessions/{activity_id}/finish", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(finished["accuracy"], 100)
        return started, finished

    def test_separate_parent_and_student_spaces_and_pdf_report(self):
        child = self.register_parent_and_child()
        self.student_login(child)

        # Child session can use learning endpoints but cannot open parent-only data.
        status, denied, _ = self.student.call("/api/dashboard")
        self.assertEqual(status, 403)
        self.assertEqual(denied["error"]["code"], "parent_access_required")

        # Parent session cannot start student activities.
        status, denied, _ = self.parent.call("/api/activities/letters/start", "POST", {"level": "basic"})
        self.assertEqual(status, 403)
        self.assertEqual(denied["error"]["code"], "student_access_required")

        status, locked, _ = self.student.call("/api/activities/letters/start", "POST", {"level": "intermediate"})
        self.assertEqual(status, 403)
        self.assertEqual(locked["error"]["code"], "level_locked")

        self.complete_level("letters", "basic")
        status, start, _ = self.student.call("/api/activities/letters/start", "POST", {"level": "intermediate"})
        self.assertEqual(status, 201)
        self.assertEqual(start["level"], "intermediate")
        self.assertEqual(len(start["questions"]), 5)
        self.assertNotIn("answer", start["questions"][0])
        self.assertTrue(any(q["type"] == "match" and len(q["pairs"]) == 3 for q in start["questions"]))

        activity_id = start["activitySessionId"]
        for question in server.QUESTION_BANK["letters"]["intermediate"]:
            status, result, _ = self.student.call(f"/api/activity-sessions/{activity_id}/answer", "POST", {
                "questionId": question["id"], "answer": question["answer"]
            })
            self.assertEqual(status, 200)
            self.assertTrue(result["correct"], (question["id"], result))

        status, finished, _ = self.student.call(f"/api/activity-sessions/{activity_id}/finish", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(finished["accuracy"], 100)

        status, dash, _ = self.student.call("/api/student/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(dash["sessions"], 2)
        letters_progress = next(s for s in dash["skills"] if s["id"] == "letters")
        self.assertEqual(letters_progress["levelSessions"]["basic"], 1)
        self.assertEqual(letters_progress["levelSessions"]["intermediate"], 1)

        # Parent independently selects the child and can download a report.
        status, selected, _ = self.parent.call("/api/children/select", "POST", {"childId": child["id"]})
        self.assertEqual(status, 200)
        status, parent_dash, _ = self.parent.call("/api/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(parent_dash["sessions"], 2)
        status, pdf, headers = self.parent.call("/api/reports/pdf", raw=True)
        self.assertEqual(status, 200)
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertTrue(any(h[0].lower() == "content-type" and h[1] == "application/pdf" for h in headers))

    def test_student_can_login_with_name_only_case_and_accent_insensitive(self):
        self.parent.call("/api/auth/register", "POST", {
            "guardianName": "María Pérez", "email": "maria@example.com", "password": "ClaveSegura2026!"
        })
        self.parent.call("/api/children", "POST", {
            "name": "María", "age": 8, "grade": "3ro de primaria", "guardianConsent": True
        })
        status, response, _ = self.student.call("/api/student/login", "POST", {"name": "  maria  "})
        self.assertEqual(status, 200)
        self.assertEqual(response["role"], "student")
        self.assertEqual(response["child"]["name"], "María")
    def test_child_profile_needs_adult_consent_but_no_pin(self):
        self.parent.call("/api/auth/register", "POST", {"guardianName": "Tutor", "email": "tutor@example.com", "password": "ClaveSegura2026!"})
        status, response, _ = self.parent.call("/api/children", "POST", {"name": "Leo", "age": 9, "grade": "4to de primaria", "guardianConsent": False})
        self.assertEqual(status, 400)
        status, response, _ = self.parent.call("/api/children", "POST", {"name": "Leo", "age": 9, "grade": "4to de primaria", "guardianConsent": True})
        self.assertEqual(status, 201)
        self.assertNotIn("studentCode", response["child"])
        self.assertNotIn("pinConfigured", response["child"])
    def test_all_skills_have_three_levels_and_multiple_question_types(self):
        for skill_id, levels in server.QUESTION_BANK.items():
            self.assertEqual(set(levels), {"basic", "intermediate", "advanced"})
            for level, questions in levels.items():
                self.assertEqual(len(questions), 5)
                self.assertTrue(all("answer" in q and "hint" in q for q in questions))
        types = {q["type"] for levels in server.QUESTION_BANK.values() for questions in levels.values() for q in questions}
        self.assertTrue({"choice", "text", "order", "match"}.issubset(types))

    def test_question_has_three_attempts_maximum(self):
        child = self.register_parent_and_child(); self.student_login(child)
        status, activity, _ = self.student.call("/api/activities/letters/start", "POST", {"level": "basic"})
        activity_id = activity["activitySessionId"]
        qid = activity["questions"][0]["id"]
        for attempt in range(1, 4):
            status, result, _ = self.student.call(f"/api/activity-sessions/{activity_id}/answer", "POST", {"questionId": qid, "answer": "N"})
            self.assertEqual(status, 200)
            self.assertEqual(result["attempt"], attempt)
            self.assertEqual(result["canRetry"], attempt < 3)
        status, response, _ = self.student.call(f"/api/activity-sessions/{activity_id}/answer", "POST", {"questionId": qid, "answer": "M"})
        self.assertEqual(status, 409)
        self.assertEqual(response["error"]["code"], "attempts_exhausted")

    def test_parent_and_student_roles_are_separated_and_can_switch_after_logout(self):
        child = self.register_parent_and_child()
        self.student_login(child)
        status, denied, _ = self.student.call("/api/children")
        self.assertEqual(status, 403)
        status, denied, _ = self.student.call("/api/reports/pdf", raw=True)
        self.assertEqual(status, 403)
        status, _, _ = self.student.call("/api/auth/logout", "POST", {})
        self.assertEqual(status, 200)
        # A fresh CSRF token is required after logout clears the CSRF cookie.
        self.student.init_csrf()
        status, login, _ = self.student.call("/api/auth/login", "POST", {"email": "maria@example.com", "password": "ClaveSegura2026!"})
        self.assertEqual(status, 200)
        status, denied, _ = self.student.call("/api/student/dashboard")
        self.assertEqual(status, 403)

    def test_duplicate_student_names_are_rejected_across_families(self):
        self.register_parent_and_child()  # Registers "Sofi".
        status, response, _ = self.parent.call("/api/children", "POST", {
            "name": "  SOFÍ  ", "age": 7, "grade": "2do de primaria", "guardianConsent": True
        })
        self.assertEqual(status, 409)
        self.assertEqual(response["error"]["code"], "duplicate_student_name")

        another_parent = ApiClient()
        another_parent.init_csrf()
        status, registered, _ = another_parent.call("/api/auth/register", "POST", {
            "guardianName": "Otro tutor", "email": "otro@example.com", "password": "OtraClave2026!"
        })
        self.assertEqual(status, 201)
        status, response, _ = another_parent.call("/api/children", "POST", {
            "name": "sofi", "age": 9, "grade": "4to de primaria", "guardianConsent": True
        })
        self.assertEqual(status, 409)
        self.assertEqual(response["error"]["code"], "duplicate_student_name")

    def test_parent_can_edit_child_profile_and_keep_learning_history(self):
        child = self.register_parent_and_child()
        self.student_login(child)
        status, started, _ = self.student.call("/api/activities/letters/start", "POST", {"level": "basic"})
        self.assertEqual(status, 201)

        status, updated, _ = self.parent.call(f"/api/children/{child['id']}/update", "POST", {
            "name": "Sofi Pérez", "age": 9, "grade": "4to de primaria"
        })
        self.assertEqual(status, 200)
        self.assertEqual(updated["child"]["name"], "Sofi Pérez")
        self.assertEqual(updated["child"]["age"], 9)
        self.assertEqual(updated["child"]["grade"], "4to de primaria")

        # Existing student session and recorded activity remain attached to the same profile.
        status, dash, _ = self.student.call("/api/student/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(dash["child"]["name"], "Sofi Pérez")
        with server.db() as con:
            count = con.execute("SELECT COUNT(*) AS n FROM activity_sessions WHERE child_id=?", (child["id"],)).fetchone()["n"]
        self.assertEqual(count, 1)

    def test_parent_cannot_rename_child_to_another_students_name(self):
        child = self.register_parent_and_child()
        status, created, _ = self.parent.call("/api/children", "POST", {
            "name": "Mateo", "age": 7, "grade": "2do de primaria", "guardianConsent": True
        })
        self.assertEqual(status, 201)
        second = created["child"]
        status, response, _ = self.parent.call(f"/api/children/{second['id']}/update", "POST", {
            "name": "  SOFÍ ", "age": 7, "grade": "2do de primaria"
        })
        self.assertEqual(status, 409)
        self.assertEqual(response["error"]["code"], "duplicate_student_name")

    def test_parent_can_delete_child_and_related_history(self):
        child = self.register_parent_and_child()
        self.student_login(child)
        status, started, _ = self.student.call("/api/activities/letters/start", "POST", {"level": "basic"})
        self.assertEqual(status, 201)
        status, _, _ = self.parent.call("/api/children/select", "POST", {"childId": child["id"]})
        self.assertEqual(status, 200)

        status, deleted, _ = self.parent.call(f"/api/children/{child['id']}/delete", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(deleted["children"], [])
        with server.db() as con:
            child_count = con.execute("SELECT COUNT(*) AS n FROM children WHERE id=?", (child["id"],)).fetchone()["n"]
            activity_count = con.execute("SELECT COUNT(*) AS n FROM activity_sessions WHERE child_id=?", (child["id"],)).fetchone()["n"]
            student_session_count = con.execute("SELECT COUNT(*) AS n FROM sessions WHERE role='student' AND active_child_id=?", (child["id"],)).fetchone()["n"]
        self.assertEqual(child_count, 0)
        self.assertEqual(activity_count, 0)
        self.assertEqual(student_session_count, 0)
        status, me, _ = self.parent.call("/api/me")
        self.assertEqual(status, 200)
        self.assertIsNone(me["activeChildId"])
        status, denied, _ = self.student.call("/api/student/dashboard")
        self.assertEqual(status, 401)

    def test_parent_cannot_edit_or_delete_another_parents_child(self):
        child = self.register_parent_and_child()
        other_parent = ApiClient(); other_parent.init_csrf()
        status, _, _ = other_parent.call("/api/auth/register", "POST", {
            "guardianName": "Otro tutor", "email": "otro@example.com", "password": "OtraClave2026!"
        })
        self.assertEqual(status, 201)
        status, response, _ = other_parent.call(f"/api/children/{child['id']}/update", "POST", {
            "name": "Nombre ajeno", "age": 8, "grade": "3ro de primaria"
        })
        self.assertEqual(status, 404)
        self.assertEqual(response["error"]["code"], "child_not_found")
        status, response, _ = other_parent.call(f"/api/children/{child['id']}/delete", "POST", {})
        self.assertEqual(status, 404)
        self.assertEqual(response["error"]["code"], "child_not_found")

    def test_every_world_and_level_has_a_server_validated_matching_minigame(self):
        self.assertEqual(len(server.SKILLS), 7)
        for skill in server.SKILLS:
            for level in ("basic", "intermediate", "advanced"):
                questions = server.QUESTION_BANK[skill["id"]][level]
                match_questions = [q for q in questions if q["type"] == "match"]
                self.assertEqual(len(match_questions), 1, (skill["id"], level))
                self.assertEqual(len(match_questions[0]["pairs"]), 3)
                self.assertTrue(match_questions[0]["answer"])

        child = self.register_parent_and_child()
        self.student_login(child)
        started, _ = self.complete_level("letters", "basic")
        match_question = next(q for q in started["questions"] if q["type"] == "match")
        self.assertIn("pairs", match_question)
        self.assertNotIn("answer", match_question)

    def test_levels_unlock_in_order_after_one_completed_adventure(self):
        child = self.register_parent_and_child()
        self.student_login(child)
        status, response, _ = self.student.call("/api/activities/syllables/start", "POST", {"level": "advanced"})
        self.assertEqual(status, 403)
        self.assertEqual(response["error"]["code"], "level_locked")

        self.complete_level("syllables", "basic")
        status, intermediate, _ = self.student.call("/api/activities/syllables/start", "POST", {"level": "intermediate"})
        self.assertEqual(status, 201)

        # An intermediate attempt alone does not unlock advanced; it must be completed.
        status, response, _ = self.student.call("/api/activities/syllables/start", "POST", {"level": "advanced"})
        self.assertEqual(status, 403)
        self.assertEqual(response["error"]["code"], "level_locked")

        self.complete_level("syllables", "intermediate")
        status, advanced, _ = self.student.call("/api/activities/syllables/start", "POST", {"level": "advanced"})
        self.assertEqual(status, 201)

    def test_student_name_must_identify_one_profile(self):
        self.register_parent_and_child()
        # Simulate a duplicate left behind by an older 3.1 database before uniqueness was enforced.
        with server.db() as con:
            first = con.execute("SELECT parent_id FROM children ORDER BY id LIMIT 1").fetchone()
            con.execute(
                "INSERT INTO children(parent_id,name,age,grade,student_code,pin_hash,consent_confirmed,created_at) VALUES(?,?,?,?,NULL,NULL,1,?)",
                (first["parent_id"], "Sofi", 7, "2do de primaria", server.utc_now())
            )
        status, response, _ = self.student.call("/api/student/login", "POST", {"name": "Sofi"})
        self.assertEqual(status, 409)
        self.assertEqual(response["error"]["code"], "student_name_ambiguous")
    def test_student_forms_and_parent_panel_show_back_and_management_controls(self):
        html = (server.BASE_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("Volver al inicio", html)
        self.assertIn("Volver al panel familiar", html)
        self.assertIn("entry-back-labeled", html)
        self.assertIn("form-back-link", html)
        self.assertIn("Editar", html)
        self.assertIn("Eliminar", html)
        self.assertIn("updateChild(event", html)
        self.assertIn("deleteChildProfile", html)
        self.assertIn("children-page-back", html)

    def test_adventure_world_ui_contains_world_levels_and_matching_game(self):
        html = (server.BASE_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("MAPA DE AVENTURAS", html)
        self.assertIn("function worldView()", html)
        self.assertIn("class=\"map-trail\"", html)
        self.assertIn("onclick=\"openWorld(", html)
        self.assertIn("level-adventure-path", html)
        self.assertIn("level-gate", html)
        self.assertNotIn('class="world-level-card', html)
        self.assertIn("Primeros pasos", html)
        self.assertIn("Nuevos descubrimientos", html)
        self.assertIn("Gran aventura", html)
        self.assertIn("Une parejas", html)
        self.assertIn("function selectMatchRight", html)
        self.assertIn("Mis medallas", html)

    def test_static_server_does_not_expose_source_or_database(self):
        status, payload, _ = self.parent.call("/server.py")
        self.assertEqual(status, 404)
        status, payload, _ = self.parent.call("/README.md")
        self.assertEqual(status, 404)

    def test_app_shell_displays_current_version_and_disables_browser_cache(self):
        status, body, headers = self.parent.call("/", raw=True)
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("VERSIÓN 4.1", html)
        header_map = {key.lower(): value.lower() for key, value in headers}
        self.assertIn("no-store", header_map.get("cache-control", ""))
        self.assertEqual(header_map.get("pragma"), "no-cache")

    def test_inactivity_notification_once_per_period_and_read(self):
        from datetime import datetime, timezone, timedelta
        child=self.register_parent_and_child()
        now=datetime.now(timezone.utc)
        with server.db() as con:
            con.execute('UPDATE children SET created_at=? WHERE id=?',(server.notices.iso(now-timedelta(days=4)),child['id']))
        status,data,_=self.parent.call('/api/notifications')
        self.assertEqual(status,200)
        inactive=[n for n in data['notifications'] if n['kind']=='inactive']
        self.assertEqual(len(inactive),1)
        self.assertEqual(inactive[0]['email_status'],'off')
        nid=inactive[0]['id']
        server.notices.scan(server.db,server.SKILLS,now=now+timedelta(hours=2))
        self.assertEqual(len([n for n in self.parent.call('/api/notifications')[1]['notifications'] if n['kind']=='inactive']),1)
        self.assertEqual(self.parent.call(f'/api/notifications/{nid}/read','POST',{})[0],200)
        self.assertTrue(next(n for n in self.parent.call('/api/notifications')[1]['notifications'] if n['id']==nid)['read_at'])
        self.student_login(child)
        self.assertEqual(self.student.call('/api/activities/letters/start','POST',{'level':'basic'})[0],201)
        server.notices.scan(server.db,server.SKILLS,now=now+timedelta(days=4))
        self.assertEqual(len([n for n in self.parent.call('/api/notifications')[1]['notifications'] if n['kind']=='inactive']),2)

    def test_notice_preferences_and_parent_isolation(self):
        child=self.register_parent_and_child(); cid=child['id']
        prefs={**server.notices.DEFAULTS,'inactive':False,'days':1,'email':True}
        route=f'/api/notifications/preferences/{cid}'
        self.assertEqual(self.parent.call(route,'POST',prefs)[0],200)
        self.assertEqual(self.parent.call('/api/notifications')[1]['children'][0]['preferences'],prefs)
        self.assertEqual(self.parent.call(route,'POST',{**prefs,'days':2})[0],400)
        self.student_login(child)
        self.assertEqual(self.student.call('/api/notifications')[0],403)
        self.assertEqual(self.student.call(route,'POST',prefs)[0],403)
        other=ApiClient();other.init_csrf();other.call('/api/auth/register','POST',{'guardianName':'Otro tutor','email':'other@example.com','password':'OtraClave2026!'})
        self.assertEqual(other.call(route,'POST',prefs)[0],404)
        self.assertEqual(other.call('/api/notifications')[1]['children'],[])
        with server.db() as con:
            con.execute('UPDATE children SET created_at=? WHERE id=?',('2020-01-01T00:00:00+00:00',cid))
        self.assertFalse(any(n['kind']=='inactive' for n in self.parent.call('/api/notifications')[1]['notifications']))
        self.assertEqual(self.parent.call(f'/api/children/{cid}/delete','POST',{})[0],200)
        with server.db() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM notification_preferences').fetchone()[0],0)
            self.assertEqual(con.execute('SELECT COUNT(*) FROM family_notifications').fetchone()[0],0)

    def test_world_achievement_and_reinforcement_and_weekly(self):
        from datetime import datetime, timezone, timedelta
        child=self.register_parent_and_child();self.student_login(child)
        for lev in ('basic','intermediate','advanced'): self.complete_level('letters',lev)
        with server.db() as con:
            con.execute('UPDATE activity_sessions SET hints_used=2 WHERE child_id=?',(child['id'],))
        data=self.parent.call('/api/notifications')[1]
        self.assertEqual(len([n for n in data['notifications'] if n['kind']=='achievement']),1)
        self.assertEqual(len([n for n in data['notifications'] if n['kind']=='reinforcement']),1)
        server.notices.scan(server.db,server.SKILLS,now=datetime.now(timezone.utc)+timedelta(days=7))
        data=self.parent.call('/api/notifications')[1]
        self.assertTrue(any(n['kind']=='weekly' and '3 actividades' in n['message'] for n in data['notifications']))

    def test_email_opt_in_and_simulated_delivery(self):
        from unittest.mock import patch
        child=self.register_parent_and_child()
        prefs={**server.notices.DEFAULTS,'days':1,'email':True,'weekly':False}
        self.parent.call(f'/api/notifications/preferences/{child["id"]}','POST',prefs)
        with server.db() as con: con.execute('UPDATE children SET created_at=? WHERE id=?',('2020-01-01T00:00:00+00:00',child['id']))
        with patch.object(server.notices,'smtp_config',return_value={'host':'mock'}), patch.object(server.notices,'send_mail') as send:
            data=self.parent.call('/api/notifications')[1]
            self.assertEqual(data['notifications'][0]['email_status'],'pending')
            server.notices.deliver(server.db);server.notices.deliver(server.db)
            send.assert_called_once_with({'host':'mock'},'maria@example.com')
            self.assertEqual(self.parent.call('/api/notifications')[1]['notifications'][0]['email_status'],'sent')

    def test_email_not_configured_keeps_web_notice(self):
        from unittest.mock import patch
        child=self.register_parent_and_child()
        self.parent.call(f'/api/notifications/preferences/{child["id"]}','POST',{**server.notices.DEFAULTS,'days':1,'email':True})
        with server.db() as con: con.execute('UPDATE children SET created_at=? WHERE id=?',('2020-01-01T00:00:00+00:00',child['id']))
        with patch.object(server.notices,'smtp_config',return_value=None):
            data=self.parent.call('/api/notifications')[1]
            self.assertFalse(data['smtpConfigured'])
            self.assertTrue(any(n['kind']=='inactive' and n['email_status']=='unconfigured' for n in data['notifications']))

    def test_legacy_database_migrates(self):
        legacy = Path(self.tmp.name) / "legacy.sqlite3"
        server.DB_PATH = legacy
        con = __import__('sqlite3').connect(legacy)
        con.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT,guardian_name TEXT NOT NULL,email TEXT NOT NULL UNIQUE,password_hash TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE children(id INTEGER PRIMARY KEY AUTOINCREMENT,parent_id INTEGER NOT NULL REFERENCES users(id),name TEXT NOT NULL,age INTEGER NOT NULL,grade TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),active_child_id INTEGER,csrf_token TEXT NOT NULL,expires_at INTEGER NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE activity_sessions(id INTEGER PRIMARY KEY AUTOINCREMENT,child_id INTEGER NOT NULL,skill_id TEXT NOT NULL,total_questions INTEGER NOT NULL,correct_answers INTEGER NOT NULL DEFAULT 0,accuracy INTEGER NOT NULL DEFAULT 0,points_earned INTEGER NOT NULL DEFAULT 0,stars_earned INTEGER NOT NULL DEFAULT 0,started_at TEXT NOT NULL,completed_at TEXT);
        CREATE TABLE answers(id INTEGER PRIMARY KEY AUTOINCREMENT,activity_session_id INTEGER NOT NULL,question_id TEXT NOT NULL,selected_answer TEXT NOT NULL,is_correct INTEGER NOT NULL,created_at TEXT NOT NULL,UNIQUE(activity_session_id,question_id));
        """)
        con.commit(); con.close()
        server.init_db()
        with server.db() as con:
            child_cols = {r["name"] for r in con.execute("PRAGMA table_info(children)")}
            session_cols = {r["name"] for r in con.execute("PRAGMA table_info(sessions)")}
            activity_cols = {r["name"] for r in con.execute("PRAGMA table_info(activity_sessions)")}
        self.assertIn("student_code", child_cols); self.assertIn("role", session_cols); self.assertIn("hints_used", activity_cols)


if __name__ == "__main__":
    unittest.main(verbosity=2)
