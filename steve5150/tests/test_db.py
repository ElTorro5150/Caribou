import sqlite3
import tempfile
import unittest
from pathlib import Path

from steve5150 import db


class ConnectionLifecycleTests(unittest.TestCase):
    def test_context_commits_and_closes_connection(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "test.sqlite3"
            with db.connect(path) as connection:
                connection.execute("CREATE TABLE value (n INTEGER)")
                connection.execute("INSERT INTO value VALUES (1)")
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")
            with db.connect(path) as reader:
                self.assertEqual(reader.execute("SELECT n FROM value").fetchone()[0], 1)

    def test_context_rolls_back_and_closes_after_exception(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "test.sqlite3"
            with db.connect(path) as connection:
                connection.execute("CREATE TABLE value (n INTEGER)")
            with self.assertRaises(RuntimeError):
                with db.connect(path) as connection:
                    connection.execute("INSERT INTO value VALUES (1)")
                    raise RuntimeError("abort transaction")
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")
            with db.connect(path) as reader:
                self.assertEqual(reader.execute("SELECT COUNT(*) FROM value").fetchone()[0], 0)
