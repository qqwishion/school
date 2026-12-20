import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from assessments.models import Assessment


@override_settings(ROOT_URLCONF='shag.preview_urls', DEBUG=False)
class PreviewExposureTests(TestCase):
    def test_admin_private_media_and_workspace_files_are_not_public(self):
        for path in ['/admin/', '/admin/login/', '/private_media/anything.pdf', '/secret.key', '/db.sqlite3', '/.env']:
            with self.subTest(path=path):
                response = self.client.get(path, secure=True)
                self.assertEqual(response.status_code, 404)
                self.assertNotContains(response, 'Traceback', status_code=404)
                self.assertNotContains(response, 'SECRET_KEY', status_code=404)

    def test_preview_serves_only_collected_static_assets(self):
        with tempfile.TemporaryDirectory() as root:
            assets = Path(root) / 'static'
            assets.mkdir()
            (assets / 'test.css').write_text('body { color: blue; }', encoding='utf-8')
            (Path(root) / 'secret.key').write_text('private-test-fixture', encoding='utf-8')
            with override_settings(STATIC_ROOT=assets):
                response = self.client.get('/static/test.css', secure=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'color: blue', b''.join(response.streaming_content))
                response.close()
                for path in ['/static/../secret.key', '/static/%2e%2e/secret.key']:
                    response = self.client.get(path, secure=True)
                    self.assertIn(response.status_code, (400, 404))
                    self.assertNotContains(response, 'private-test-fixture', status_code=response.status_code)

    def test_preview_seed_refuses_the_working_database(self):
        before = Assessment.objects.count()
        with self.assertRaises(CommandError):
            call_command('seed_preview')
        self.assertEqual(Assessment.objects.count(), before)
