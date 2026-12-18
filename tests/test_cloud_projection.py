import copy
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from cloudflare import projection_sql, validate_projection


def fixture():
    return {'version': 1, 'terms': [{'id': 3, 'slug': 'atelier', 'name': 'Atelier', 'count': 1}], 'posts': [{
        'id': 11, 'date': '2026-01-01T12:00:00', 'date_gmt': '2026-01-01T11:00:00',
        'modified': '2026-01-01T12:00:00', 'modified_gmt': '2026-01-01T11:00:00',
        'slug': 'nouvelle-1', 'status': 'publish', 'type': 'news', 'link': 'https://studio-demo.example/actualites/nouvelle-1/',
        'title': {'rendered': "L'atelier"}, 'content': {'rendered': '<p>Bonjour</p>', 'protected': False},
        'excerpt': {'rendered': '<p>Bonjour</p>', 'protected': False}, 'news_topic': [3],
        'acf': {'subtitle': 'Démo', 'image': 6, 'related': [11], 'panel': {'label': 'À découvrir', 'linked_news': 11}},
    }]}


class ProjectionTests(unittest.TestCase):
    def test_explicit_contract(self):
        validate_projection(fixture())
        for field in ['author', 'password', 'meta']:
            projection = fixture()
            projection['posts'][0][field] = 'unexpected'
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                validate_projection(projection)

    def test_private_status_and_acf_reference_are_refused(self):
        for status in ['draft', 'private', 'future']:
            projection = fixture()
            projection['posts'][0]['status'] = status
            with self.subTest(status=status), self.assertRaises(RuntimeError):
                validate_projection(projection)
        projection = fixture()
        projection['posts'][0]['acf']['related'] = [999]
        with self.assertRaises(RuntimeError):
            validate_projection(projection)

    def test_nested_private_reference_and_secret_are_refused(self):
        projection = fixture()
        projection['posts'][0]['acf']['panel']['linked_news'] = 999
        with self.assertRaises(RuntimeError):
            validate_projection(projection)
        projection = fixture()
        projection['posts'][0]['acf']['panel']['label'] = 'SENSITIVE_LOCAL_PASSWORD'
        with self.assertRaises(RuntimeError):
            validate_projection(projection, [b'SENSITIVE_LOCAL_PASSWORD'])

    def test_sql_quotes_and_retries_preserve_data(self):
        projection = fixture()
        projection['posts'][0]['title']['rendered'] = "'); DROP TABLE public_posts; --"
        sql = projection_sql(projection, 'release-1', 'static-1', 'hash-1')
        with sqlite3.connect(':memory:') as db:
            db.executescript(sql)
            db.executescript(sql)
            rows = db.execute('SELECT title_sort FROM public_posts').fetchall()
            self.assertEqual(rows, [("'); DROP TABLE public_posts; --",)])

    def test_releases_are_isolated_and_retained(self):
        first = fixture()
        second = copy.deepcopy(first)
        second['posts'][0]['title']['rendered'] = 'Nouvelle version'
        with sqlite3.connect(':memory:') as db:
            db.execute('PRAGMA foreign_keys=ON')
            db.executescript(projection_sql(first, 'release-1', 'static-1', 'hash-1'))
            db.executescript(projection_sql(second, 'release-2', 'static-2', 'hash-2'))
            self.assertEqual(db.execute('SELECT title_sort FROM public_posts WHERE release_id = ?', ['release-1']).fetchone()[0], "L'atelier")
            self.assertEqual(db.execute('SELECT title_sort FROM public_posts WHERE release_id = ?', ['release-2']).fetchone()[0], 'Nouvelle version')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM public_posts').fetchone()[0], 2)


if __name__ == '__main__':
    unittest.main()
