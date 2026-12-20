import json
import tempfile
import uuid
from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from library.models import User
from .documents import example_docx, read_docx
from .forms import AnswersForm, QuestionForm
from .models import Assessment, Question, Room, Attempt
from .services import answer_matches
from .task_bank import TASKS, BANK, question_data


class TaskBankTests(TestCase):
    def test_order_boundaries_and_choice_case_are_not_lost_during_grading(self):
        self.assertFalse(answer_matches('order', 'a\nb\na b', 'a b\na\nb'))
        self.assertTrue(answer_matches('order', 'Первый шаг\n Второй шаг ', 'Первый шаг\nВторой шаг'))
        self.assertFalse(answer_matches('choice', 'А', 'а'))
        self.assertTrue(answer_matches('short', '  ОТВЕТ  с пробелами ', 'ответ с пробелами'))

    def test_at_least_150_distinct_valid_tasks_with_answer_keys(self):
        self.assertGreaterEqual(len(TASKS), 150)
        self.assertEqual(len(BANK), len(TASKS))
        fingerprints = {json.dumps({key: task[key] for key in ('prompt', 'options', 'scene')}, sort_keys=True, ensure_ascii=False) for task in TASKS}
        self.assertEqual(len(fingerprints), len(TASKS))
        for task in TASKS:
            with self.subTest(id=task['id']):
                values = question_data(task)
                scene = values.pop('scene')
                values.update(visual_kind=scene.get('kind', ''), visual_left=scene.get('left'),
                    visual_right=scene.get('right'), visual_symbol=scene.get('symbol', ''))
                form = QuestionForm(values)
                self.assertTrue(form.is_valid(), form.errors)
                self.assertTrue(task['correct_answer'])
                self.assertIn(task['grade'], (1, 2, 3, 4))
                self.assertTrue(task['topic'])

    def test_arithmetic_answers_match_visual_scenes(self):
        for task in TASKS:
            scene = task['scene']
            if not scene or scene['kind'] == 'compare':
                continue
            expected = scene['left']
            if scene['kind'] == 'addition':
                expected += scene['right']
            elif scene['kind'] == 'takeaway':
                expected -= scene['right']
            self.assertEqual(task['correct_answer'], str(expected), task['id'])


class DocumentTests(TestCase):
    def document(self, paragraphs, extra=None):
        buffer = BytesIO()
        with ZipFile(buffer, 'w', ZIP_DEFLATED) as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('word/document.xml', paragraphs)
            for name, content in (extra or {}).items():
                archive.writestr(name, content)
        return SimpleUploadedFile('tasks.docx', buffer.getvalue())

    def test_example_imports_keys_options_scenes_and_free_text(self):
        file = SimpleUploadedFile('example.docx', example_docx())
        result = read_docx(file)
        self.assertEqual(len(result['tasks']), 4)
        self.assertEqual(result['tasks'][0]['correct_answer'], '5')
        self.assertEqual(result['tasks'][0]['scene']['kind'], 'addition')
        self.assertEqual(result['tasks'][1]['kind'], 'short')
        self.assertEqual(result['tasks'][3]['kind'], 'text')
        self.assertEqual(file.tell(), 0)
        self.assertFalse(result['warnings'])

    def test_automatic_numbering_and_bullets_are_recognized(self):
        xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        for text, number in [('Сколько будет два плюс два?', '1'), ('Три', '2'), ('Четыре', '2'), ('Ответ: Четыре', None)]:
            props = f'<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{number}"/></w:numPr></w:pPr>' if number else ''
            xml += f'<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>'
        xml += '</w:body></w:document>'
        numbering = '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        for ident, fmt in [('1', 'decimal'), ('2', 'bullet')]:
            numbering += f'<w:abstractNum w:abstractNumId="{ident}"><w:lvl w:ilvl="0"><w:numFmt w:val="{fmt}"/></w:lvl></w:abstractNum><w:num w:numId="{ident}"><w:abstractNumId w:val="{ident}"/></w:num>'
        numbering += '</w:numbering>'
        result = read_docx(self.document(xml, {'word/numbering.xml': numbering}))
        self.assertEqual(len(result['tasks']), 1)
        self.assertEqual(result['tasks'][0]['options'], ['Три', 'Четыре'])
        self.assertEqual(result['tasks'][0]['correct_answer'], 'Четыре')

    def test_no_answer_is_invented_when_key_is_missing(self):
        xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        for text in ['1. Выбери число.', 'А) 1', 'Б) 2']:
            xml += f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
        result = read_docx(self.document(xml + '</w:body></w:document>'))
        self.assertEqual(result['tasks'][0]['correct_answer'], '')
        self.assertTrue(result['warnings'])

    def test_unsafe_archives_and_xml_are_rejected(self):
        for xml, extra in [
            ('<!DOCTYPE x [<!ENTITY x "hello">]><x>&x;</x>', {}),
            ('<document/>', {'word/vbaProject.bin': b'MZ'}),
            ('<document/>', {'../outside.xml': b'x'}),
            ('<document/>', {'word/huge.xml': b'x' * (2 * 1024 * 1024)}),
            ('<broken', {}),
        ]:
            with self.subTest(extra=list(extra)), self.assertRaises(ValidationError):
                read_docx(self.document(xml, extra))


class StudioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = User.objects.create_user('studio-teacher@example.test', 'Safe-test-382!')
        cls.other = User.objects.create_user('studio-other@example.test', 'Safe-test-382!')

    def setUp(self):
        self.client.force_login(self.teacher)

    def payload(self, ids=None):
        return {'creation_key': str(uuid.uuid4()), 'title': 'Наш маршрут', 'subject': 'Смешанная работа',
            'grade': '1–4 классы', 'untimed': True, 'duration': 40,
            'tasks': [BANK[key] for key in (ids or ['m-add-1', 'l-order-2'])]}

    def build(self, data=None):
        return self.client.post(reverse('assessment_build'), json.dumps(data or self.payload()), content_type='application/json')

    def test_workshop_and_demo_work_for_guests_without_personal_data(self):
        guest = Client()
        self.assertContains(guest.get(reverse('assessment_studio')), '160')
        response = guest.get(reverse('assessment_demo'))
        self.assertContains(response, 'Маленькая экспедиция')
        self.assertNotContains(response, 'name="participant"')
        self.assertNotContains(response, 'correct_answer')
        self.assertEqual(Attempt.objects.count(), 0)

    def test_build_is_atomic_idempotent_and_preserves_widgets(self):
        data = self.payload()
        first, retry = self.build(data), self.build(data)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(retry.json()['url'], first.json()['url'])
        self.assertEqual(Assessment.objects.count(), 1)
        item = Assessment.objects.get()
        self.assertTrue(item.untimed)
        self.assertEqual(item.presentation, 'journey')
        self.assertEqual(item.questions.count(), 2)
        self.assertEqual(item.questions.first().scene['kind'], 'addition')
        self.assertEqual(item.questions.last().kind, 'order')
        self.client.post(reverse('assessment_copy', args=[item.pk]))
        copy = Assessment.objects.exclude(pk=item.pk).get()
        self.assertEqual(copy.questions.first().scene, item.questions.first().scene)
        self.assertTrue(copy.untimed)
        self.assertEqual(copy.presentation, 'journey')
        self.assertIsNone(copy.creation_key)

    def test_invalid_last_task_leaves_no_partial_work(self):
        data = self.payload()
        data['tasks'] = [dict(task) for task in data['tasks']]
        data['tasks'][-1] = {**data['tasks'][-1], 'correct_answer': 'Неизвестный элемент'}
        response = self.build(data)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['question'], 1)
        self.assertEqual(Assessment.objects.count(), 0)
        self.assertEqual(Question.objects.count(), 0)

    def test_build_and_import_require_authentication_and_csrf(self):
        self.assertEqual(Client().post(reverse('assessment_build'), {}).status_code, 302)
        self.assertEqual(Client().post(reverse('assessment_import'), {}).status_code, 302)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.teacher)
        self.assertEqual(secure.post(reverse('assessment_build'), json.dumps(self.payload()), content_type='application/json').status_code, 403)
        self.assertEqual(secure.post(reverse('assessment_import'), {}).status_code, 403)
        self.assertEqual(self.client.get(reverse('assessment_build')).status_code, 405)

    def test_import_only_returns_draft_without_attaching_source_or_publishing(self):
        response = self.client.post(reverse('assessment_import'), {'file': SimpleUploadedFile('source.docx', example_docx())})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['tasks']), 4)
        self.assertEqual(Assessment.objects.count(), 0)
        self.assertEqual(Question.objects.count(), 0)

    def test_order_input_validation_and_server_grading(self):
        self.build()
        item = Assessment.objects.get()
        room = Room.objects.create(assessment=item, group='Начальная школа')
        student = Client()
        student.post(reverse('assessment_join'), {'code': room.code, 'participant': 'Путешественник'})
        attempt = Attempt.objects.get(room=room)
        questions = list(item.questions.all())
        data = {f'q_{question.pk}': question.correct_answer for question in questions}
        bad = {**data, f'q_{questions[-1].pk}': 'Подставленный элемент'}
        self.assertEqual(student.post(reverse('assessment_save', args=[attempt.pk]), bad).status_code, 400)
        response = student.get(reverse('assessment_work', args=[attempt.pk]))
        self.assertContains(response, 'player-shell')
        self.assertNotContains(response, 'correct_answer')
        student.post(reverse('assessment_work', args=[attempt.pk]), data)
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 2)

    def test_untimed_has_no_deadline_but_teacher_closure_still_finishes_work(self):
        self.build()
        item = Assessment.objects.get()
        room = Room.objects.create(assessment=item, group='Класс')
        student = Client()
        student.post(reverse('assessment_join'), {'code': room.code, 'participant': 'Участник'})
        attempt = Attempt.objects.get()
        Attempt.objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(days=2))
        attempt.refresh_from_db()
        self.assertIsNone(attempt.deadline)
        self.assertFalse(attempt.expired)
        self.assertIsNone(student.post(reverse('assessment_save', args=[attempt.pk]), {}).json()['deadline'])
        self.client.post(reverse('assessment_close', args=[room.pk]))
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)
        self.assertTrue(attempt.expired)

    def test_old_tab_cannot_overwrite_saved_answers_or_submit_stale_form(self):
        self.build(self.payload(['m-add-1']))
        item = Assessment.objects.get()
        room = Room.objects.create(assessment=item, group='Класс')
        student = Client()
        student.post(reverse('assessment_join'), {'code': room.code, 'participant': 'Участник'})
        attempt = Attempt.objects.get()
        question = item.questions.get()
        data = {f'q_{question.pk}': question.correct_answer, 'version': '0'}
        url = reverse('assessment_save', args=[attempt.pk])
        response = student.post(url, data)
        self.assertEqual(response.json()['version'], 1)
        data[f'q_{question.pk}'] = question.choices[0] if question.choices[0] != question.correct_answer else question.choices[1]
        response = student.post(url, data)
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()['conflict'])
        self.assertEqual(student.post(reverse('assessment_work', args=[attempt.pk]), data).status_code, 409)
        attempt.refresh_from_db()
        self.assertIsNone(attempt.submitted_at)
        self.assertEqual(attempt.answers.get().text, question.correct_answer)

    def test_preview_is_owner_only_and_does_not_create_attempts(self):
        self.build()
        item = Assessment.objects.get()
        self.assertEqual(self.client.get(reverse('assessment_preview', args=[item.pk])).status_code, 200)
        self.assertEqual(Attempt.objects.count(), 0)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('assessment_preview', args=[item.pk])).status_code, 404)
