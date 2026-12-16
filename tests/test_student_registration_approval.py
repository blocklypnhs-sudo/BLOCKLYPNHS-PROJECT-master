from flask import session

from backend import app as app_module


class FakeCursor:
    def __init__(self, rowcount=1):
        self.rowcount = rowcount
        self.query = ''
        self.params = ()
        self.executed = []
        self.lastrowid = 8

    def execute(self, query, params=()):
        self.query = query
        self.params = params
        self.executed.append((query, params))

    def fetchall(self):
        if self.query.startswith('SHOW COLUMNS FROM students'):
            return [
                {'Field': 'username'},
                {'Field': 'full_name'},
                {'Field': 'lrn'},
            ]
        if 'FROM teachers' in self.query:
            return [{'id': 42, 'username': 'teacher42', 'full_name': 'Teacher 42'}]
        if 'FROM students s' in self.query:
            return [{'id': 8, 'full_name': 'Pending Student'}]
        return []

    def fetchone(self):
        if 'FROM teachers' in self.query:
            return {'id': 42}
        return None

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self.cursor_instance = cursor
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, dictionary=True):
        return self.cursor_instance

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


def teacher_client(teacher_id=42):
    client = app_module.app.test_client()
    with client.session_transaction() as user_session:
        user_session['role'] = 'teacher'
        user_session['user_id'] = teacher_id
    return client


def test_registration_page_lists_the_available_teacher(monkeypatch):
    cursor = FakeCursor()
    monkeypatch.setattr(app_module, 'get_db_connection', lambda: FakeConnection(cursor))

    response = app_module.app.test_client().get('/registeracc')

    assert response.status_code == 200
    assert b'<option value="42">Teacher 42</option>' in response.data
    assert b'Your teacher must approve your account before you can sign in.' in response.data
    assert "LOWER(username) <> 'admin'" in cursor.executed[0][0]
    assert "LOWER(COALESCE(full_name, '')) <> 'system administrator'" in cursor.executed[0][0]


def test_new_student_account_is_created_pending_for_selected_teacher(monkeypatch):
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    monkeypatch.setattr(app_module, 'get_db_connection', lambda: connection)
    monkeypatch.setattr(app_module, '_get_valid_student_otp', lambda *args: ({'id': 3}, None))
    monkeypatch.setattr(app_module, 'hash_password', lambda password: 'hashed-password')
    monkeypatch.setattr(app_module, '_email_is_usable', lambda email: True)
    monkeypatch.setattr(app_module, 'log_audit', lambda *args, **kwargs: None)

    response = app_module.app.test_client().post(
        '/create_account',
        json={
            'lrn': '123456789012',
            'full_name': 'New Student',
            'password': 'StrongPass123!',
            'grade_level': 'Grade 11',
            'email': 'student@example.com',
            'teacher_id': '42',
            'challenge_id': 'challenge',
            'otp': '123456',
        },
    )

    assert response.status_code == 200
    assert response.get_json()['success'] is True
    insert_query, insert_params = next(
        (query, params) for query, params in cursor.executed
        if query.lstrip().startswith('INSERT INTO students')
    )
    assert "'pending'" in insert_query
    assert 'teacher_id' in insert_query
    assert insert_params[6] == 42
    assert connection.commits >= 1


def test_student_registration_requires_a_special_character():
    response = app_module.app.test_client().post(
        '/create_account',
        json={
            'lrn': '123456789012',
            'full_name': 'New Student',
            'password': 'Password123',
            'grade_level': 'Grade 11',
            'email': 'student@example.com',
            'teacher_id': '42',
        },
    )

    assert response.status_code == 400
    assert response.get_json()['success'] is False
    assert 'special character' in response.get_json()['message']


def test_pending_student_cannot_start_a_session():
    connection = FakeConnection(FakeCursor())
    with app_module.app.test_request_context('/'):
        response, status = app_module._finish_student_login(
            connection.cursor_instance,
            connection,
            {'id': 8, 'approval_status': 'pending'},
        )

        assert status == 403
        assert response.get_json()['success'] is False
        assert 'awaiting teacher approval' in response.get_json()['message']
        assert session.get('role') is None
        assert connection.commits == 1


def test_pending_registration_list_is_scoped_to_logged_in_teacher(monkeypatch):
    cursor = FakeCursor()
    monkeypatch.setattr(app_module, 'get_db_connection', lambda: FakeConnection(cursor))

    response = teacher_client(teacher_id=42).get('/get_pending_student_registrations')

    assert response.status_code == 200
    assert response.get_json()['students'] == [{'id': 8, 'full_name': 'Pending Student'}]
    query = cursor.executed[-1][0]
    assert 's.teacher_id = %s' in query
    assert "s.approval_status = 'pending'" in query
    assert cursor.executed[-1][1] == (42,)


def test_teacher_can_only_review_a_pending_registration_assigned_to_them(monkeypatch):
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    monkeypatch.setattr(app_module, 'get_db_connection', lambda: connection)
    monkeypatch.setattr(app_module, 'log_audit', lambda *args, **kwargs: None)

    response = teacher_client(teacher_id=42).post(
        '/review_student_registration',
        json={'student_id': 8, 'action': 'approve'},
    )

    assert response.status_code == 200
    assert response.get_json()['success'] is True
    query, params = cursor.executed[0]
    assert 'teacher_id = %s' in query
    assert "approval_status = 'pending'" in query
    assert params == ('approved', 8, 42)
    assert connection.commits >= 1


def test_registration_review_rejects_non_owned_or_already_reviewed_student(monkeypatch):
    cursor = FakeCursor(rowcount=0)
    connection = FakeConnection(cursor)
    monkeypatch.setattr(app_module, 'get_db_connection', lambda: connection)
    monkeypatch.setattr(app_module, 'log_audit', lambda *args, **kwargs: None)

    response = teacher_client(teacher_id=42).post(
        '/review_student_registration',
        json={'student_id': 8, 'action': 'reject'},
    )

    assert response.status_code == 404
    assert response.get_json()['success'] is False
    assert connection.rollbacks == 1
