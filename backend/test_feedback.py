import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from backend import feedback


class _Cursor:
    def __init__(self):
        self.query = ''
        self.params = ()

    def execute(self, query, params=()):
        self.query = query
        self.params = params

    def fetchall(self):
        return [{'id': 1, 'created_at': '2026-12-19 22:16'}]

    def close(self):
        pass


class _Connection:
    def __init__(self):
        self.cursor_instance = _Cursor()

    def cursor(self, dictionary=True):
        return self.cursor_instance

    def close(self):
        pass


def test_student_feedback_returns_formatted_creation_timestamp(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(feedback, 'get_db_connection', lambda: connection)

    result = feedback.FeedbackManager.get_student_feedback(7)

    assert result['feedback'][0]['created_at'] == '2026-12-19 22:16'
    assert "DATE_FORMAT(created_at, '%Y-%m-%d %H:%i') AS created_at" in connection.cursor_instance.query
    assert '%%Y' not in connection.cursor_instance.query
    assert connection.cursor_instance.params == (7, 50)
