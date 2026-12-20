import tempfile
from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from library.models import User
from .forms import AssessmentForm
from .models import Answer, Assessment, Attempt, Question, Room


class AssessmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = User.objects.create_user('teacher@example.test', 'Safe-test-382!', first_name='Учитель')
        cls.other = User.objects.create_user('other@example.test', 'Safe-test-382!', first_name='Другой')
        cls.assessment = Assessment.objects.create(owner=cls.teacher, title='Контрольная по дробям',
            subject='Математика', grade='6', duration=40)
        cls.short = Question.objects.create(assessment=cls.assessment, prompt='Секретный вопрос',
            kind='short', correct_answer='Секретный ключ', points=3)
        cls.text = Question.objects.create(assessment=cls.assessment, prompt='Объясните решение', kind='text', points=5)
        cls.choice = Question.objects.create(assessment=cls.assessment, prompt='Выберите число', kind='choice',
            options='3\n4', correct_answer='4', points=2)
        cls.room = Room.objects.create(assessment=cls.assessment, group='6 А')

    def setUp(self):
        self.client.force_login(self.teacher)
        self.student = Client()

    def join(self, client=None, participant='Ученик 1'):
        client = client or self.student
        response = client.post(reverse('assessment_join'), {'code': self.room.code.lower(), 'participant': participant})
        self.assertEqual(response.status_code, 302)
        return Attempt.objects.get(pk=client.session['assessment_attempts'][str(self.room.pk)])

    def answers(self):
        return {f'q_{self.short.pk}': '  секретный   КЛЮЧ ', f'q_{self.text.pk}': 'Моё решение', f'q_{self.choice.pk}': '4'}

    def test_create_and_edit_dynamic_questions(self):
        response = self.client.post(reverse('assessment_create'), {
            'title': 'Новая работа', 'subject': 'Русский язык', 'grade': '7', 'duration': 45,
            'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 0,
            'questions-0-prompt': 'Сколько букв?', 'questions-0-kind': 'short',
            'questions-0-correct_answer': '33', 'questions-0-points': 2,
        })
        self.assertEqual(response.status_code, 302)
        item = Assessment.objects.get(title='Новая работа')
        self.assertEqual(item.owner, self.teacher)
        self.assertEqual(item.questions.get().correct_answer, '33')
        self.assertContains(self.client.get(reverse('assessment_edit', args=[item.pk])), '33')
        self.assertContains(self.client.get(reverse('assessments')), item.title)

    def test_invalid_question_or_empty_set_saves_nothing(self):
        data = {'title': 'Ошибка', 'subject': 'Тест', 'grade': '7', 'duration': 40,
            'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 0,
            'questions-0-prompt': 'Вопрос', 'questions-0-kind': 'choice',
            'questions-0-options': 'А\nБ', 'questions-0-correct_answer': 'В', 'questions-0-points': 1}
        self.assertContains(self.client.post(reverse('assessment_create'), data), 'Ответ должен совпадать')
        data['questions-0-DELETE'] = 'on'
        self.assertContains(self.client.post(reverse('assessment_create'), data), 'Добавьте хотя бы один вопрос')
        self.assertFalse(Assessment.objects.filter(title='Ошибка').exists())

    def test_join_resume_and_session_bound_access(self):
        attempt = self.join()
        self.join()
        self.assertEqual(self.room.attempts.count(), 1)
        url = reverse('assessment_work', args=[attempt.pk])
        self.assertContains(self.student.get(url), 'Секретный вопрос')
        self.assertNotContains(self.student.get(url), 'Секретный ключ')
        self.assertEqual(Client().get(url).status_code, 404)
        self.assertEqual(Client().post(reverse('assessment_save', args=[attempt.pk]), self.answers()).status_code, 404)
        self.assertIn('no-store', self.student.get(url)['Cache-Control'])

    def test_autosave_submit_grade_and_review(self):
        attempt = self.join()
        save_url = reverse('assessment_save', args=[attempt.pk])
        self.assertEqual(self.student.post(save_url, self.answers()).status_code, 200)
        self.assertContains(self.student.get(reverse('assessment_work', args=[attempt.pk])), 'Моё решение')
        self.student.post(reverse('assessment_work', args=[attempt.pk]), self.answers())
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)
        self.assertEqual(attempt.score, 5)
        self.assertTrue(attempt.needs_review)
        self.assertEqual(self.student.post(save_url, {}).status_code, 409)
        self.assertContains(self.student.get(reverse('assessment_work', args=[attempt.pk])), 'Работа сдана')
        review_url = reverse('assessment_review', args=[attempt.pk])
        self.assertContains(self.client.get(review_url), 'Моё решение')
        review = {}
        for answer in attempt.answers.all():
            review[f'score_{answer.pk}'] = answer.question.points
            review[f'feedback_{answer.pk}'] = 'Хорошо'
        self.assertRedirects(self.client.post(review_url, review), reverse('assessment_room', args=[self.room.pk]))
        self.assertFalse(attempt.needs_review)
        self.assertEqual(attempt.score, 10)
        review[f'score_{attempt.answers.first().pk}'] = 101
        self.assertEqual(self.client.post(review_url, review).status_code, 200)
        self.assertEqual(attempt.score, 10)

    def test_deadline_rejects_late_changes_and_grades_saved_answers(self):
        attempt = self.join()
        self.student.post(reverse('assessment_save', args=[attempt.pk]), self.answers())
        Attempt.objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(minutes=41))
        self.student.post(reverse('assessment_work', args=[attempt.pk]), {f'q_{self.short.pk}': 'поздний ответ'})
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)
        self.assertEqual(attempt.answers.get(question=self.short).text, 'секретный   КЛЮЧ')
        self.assertEqual(attempt.score, 5)

    def test_close_submits_saved_work_and_prevents_new_joins(self):
        attempt = self.join()
        self.student.post(reverse('assessment_save', args=[attempt.pk]), self.answers())
        self.assertEqual(self.client.get(reverse('assessment_close', args=[self.room.pk])).status_code, 405)
        self.client.post(reverse('assessment_close', args=[self.room.pk]))
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)
        self.assertEqual(attempt.score, 5)
        self.assertContains(Client().post(reverse('assessment_join'), {'code': self.room.code, 'participant': 'Поздно'}),
            'Код не найден')

    def test_expired_autosave_and_repeated_submit_cannot_change_answers(self):
        attempt = self.join()
        self.student.post(reverse('assessment_save', args=[attempt.pk]), self.answers())
        Attempt.objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(minutes=41))
        self.assertEqual(self.student.post(reverse('assessment_save', args=[attempt.pk]), {}).status_code, 409)
        self.student.post(reverse('assessment_work', args=[attempt.pk]), {})
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 5)
        self.assertEqual(attempt.answers.get(question=self.text).text, 'Моё решение')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('assessment_review', args=[attempt.pk])).status_code, 404)

    def test_teacher_isolation_and_immutable_launched_questions(self):
        self.assertRedirects(self.client.get(reverse('assessment_edit', args=[self.assessment.pk])),
            reverse('assessment_detail', args=[self.assessment.pk]))
        self.client.force_login(self.other)
        for name, pk in [('assessment_detail', self.assessment.pk), ('assessment_edit', self.assessment.pk),
                         ('assessment_room', self.room.pk), ('assessment_export', self.room.pk)]:
            self.assertEqual(self.client.get(reverse(name, args=[pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('assessment_launch', args=[self.assessment.pk]), {'group': '8'}).status_code, 404)
        self.assertEqual(self.client.post(reverse('assessment_close', args=[self.room.pk])).status_code, 404)

    def test_csv_unicode_formula_escaping_and_expiry(self):
        attempt = self.join(participant='=HYPERLINK(1)')
        Attempt.objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(minutes=41))
        response = self.client.get(reverse('assessment_export', args=[self.room.pk]))
        self.assertTrue(response.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn("'=HYPERLINK(1)", response.content.decode('utf-8-sig'))
        self.assertIn('На проверке', response.content.decode('utf-8-sig'))
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)

    def test_invalid_choice_cannot_be_saved(self):
        attempt = self.join()
        data = self.answers()
        data[f'q_{self.choice.pk}'] = 'Поддельный вариант'
        self.assertEqual(self.student.post(reverse('assessment_save', args=[attempt.pk]), data).status_code, 400)
        self.assertTrue(all(not a.text for a in attempt.answers.all()))

    def test_copy_preserves_keys_and_allows_editing_without_touching_results(self):
        response = self.client.post(reverse('assessment_copy', args=[self.assessment.pk]))
        copy = Assessment.objects.exclude(pk=self.assessment.pk).get()
        self.assertRedirects(response, reverse('assessment_edit', args=[copy.pk]))
        self.assertEqual(copy.questions.count(), 3)
        self.assertEqual(copy.questions.first().correct_answer, self.short.correct_answer)
        self.assertFalse(copy.rooms.exists())
        self.assertEqual(self.assessment.rooms.count(), 1)

    def test_csrf_required_for_join_save_and_teacher_actions(self):
        csrf_client = Client(enforce_csrf_checks=True)
        self.assertEqual(csrf_client.post(reverse('assessment_join'), {}).status_code, 403)
        csrf_client.force_login(self.teacher)
        self.assertEqual(csrf_client.post(reverse('assessment_launch', args=[self.assessment.pk]), {'group': '7'}).status_code, 403)
        self.assertEqual(csrf_client.post(reverse('assessment_close', args=[self.room.pk])).status_code, 403)

    def test_file_validation_and_private_delivery(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            self.assessment.file = SimpleUploadedFile('work.pdf', b'%PDF-1.4\nassessment')
            self.assessment.save()
            widget = str(AssessmentForm(instance=self.assessment)['file'])
            self.assertIn('file-clear', widget)
            self.assertNotIn('href=', widget)
            url = reverse('assessment_file', args=[self.assessment.pk])
            teacher_file = self.client.get(url)
            self.assertEqual(teacher_file['Content-Type'], 'application/pdf')
            self.assertIn('no-store', teacher_file['Cache-Control'])
            self.assertTrue(b''.join(teacher_file.streaming_content).startswith(b'%PDF-'))
            self.assertEqual(Client().get(url).status_code, 404)
            self.join()
            student_file = self.student.get(url)
            self.assertEqual(student_file.status_code, 200)
            self.assertTrue(b''.join(student_file.streaming_content).startswith(b'%PDF-'))
            self.student.post(reverse('assessment_work', args=[self.student.session['assessment_attempts'][str(self.room.pk)]]), {})
            self.assertEqual(self.student.get(url).status_code, 404)
        data = {'title': 'Файл', 'subject': 'Математика', 'grade': '7', 'duration': 40}
        invalid = AssessmentForm(data, {'file': SimpleUploadedFile('fake.pdf', b'not pdf')})
        self.assertFalse(invalid.is_valid())
        document = BytesIO()
        with ZipFile(document, 'w') as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('word/document.xml', '<document/>')
        valid = AssessmentForm(data, {'file': SimpleUploadedFile('work.docx', document.getvalue())})
        self.assertTrue(valid.is_valid(), valid.errors)


class SharedMediaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user('media-author@example.test', 'Safe-test-382!')
        cls.colleague = User.objects.create_user('media-colleague@example.test', 'Safe-test-382!')
        cls.original = Assessment.objects.create(owner=cls.author, title='Дроби и проценты',
            subject='Математика', grade='6 класс', duration=30)
        Question.objects.create(assessment=cls.original, prompt='Четверть от 80?', kind='short',
            correct_answer='Ключ только в копии', points=3)

    def setUp(self):
        self.client.force_login(self.author)

    def publish(self):
        return self.client.post(reverse('assessment_share', args=[self.original.pk]), {'action': 'publish'})

    def test_guest_landing_and_private_work_absent_from_library(self):
        guest = Client()
        self.assertContains(guest.get(reverse('assessments')), 'Открыть мастерскую')
        self.assertNotContains(guest.get(reverse('assessment_media')), self.original.title)
        self.assertEqual(guest.get(reverse('assessment_media_detail', args=[self.original.pk])).status_code, 404)
        self.client.force_login(self.colleague)
        self.assertEqual(self.client.post(reverse('assessment_copy', args=[self.original.pk])).status_code, 404)

    def test_publication_copy_and_unpublish_preserve_private_results(self):
        room = Room.objects.create(assessment=self.original, group='6 А')
        attempt = Attempt.objects.create(room=room, participant='Личное имя ученика')
        Answer.objects.create(attempt=attempt, question=self.original.questions.get(), text='Личный ответ')
        self.publish()
        self.original.refresh_from_db()
        self.assertIsNotNone(self.original.shared_at)
        url = reverse('assessment_media_detail', args=[self.original.pk])
        response = Client().get(url)
        self.assertContains(response, self.original.title)
        self.assertNotContains(response, 'Ключ только в копии')
        self.client.force_login(self.colleague)
        response = self.client.get(url)
        self.assertContains(response, 'Четверть от 80?')
        for secret in ['Ключ только в копии', 'Личное имя ученика', 'Личный ответ', room.code]:
            self.assertNotContains(response, secret)
        self.client.post(reverse('assessment_copy', args=[self.original.pk]))
        copy = Assessment.objects.get(owner=self.colleague)
        self.assertFalse(copy.is_shared)
        self.assertIsNone(copy.shared_at)
        self.assertEqual(copy.questions.get().correct_answer, 'Ключ только в копии')
        self.assertFalse(copy.rooms.exists())
        copy.questions.update(prompt='Изменённый вопрос')
        self.assertEqual(self.original.questions.get().prompt, 'Четверть от 80?')
        self.client.force_login(self.author)
        self.client.post(reverse('assessment_share', args=[self.original.pk]), {'action': 'unpublish'})
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(reverse('assessment_media')), self.original.title)
        self.assertEqual(Attempt.objects.get(pk=attempt.pk).answers.get().text, 'Личный ответ')
        self.client.force_login(self.colleague)
        self.assertEqual(self.client.post(reverse('assessment_copy', args=[self.original.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('assessment_edit', args=[copy.pk])).status_code, 200)

    def test_share_is_owner_only_post_only_and_csrf_protected(self):
        url = reverse('assessment_share', args=[self.original.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {'action': 'invalid'}).status_code, 400)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.author)
        self.assertEqual(secure.post(url, {'action': 'publish'}).status_code, 403)
        self.client.force_login(self.colleague)
        self.assertEqual(self.client.post(url, {'action': 'publish'}).status_code, 404)

    def test_search_filters_and_pagination(self):
        self.publish()
        Assessment.objects.create(owner=self.author, title='Рассказ', subject='Русский язык',
            grade='7 класс', duration=40, is_shared=True, shared_at=timezone.now(), file='attachments/example.pdf')
        url = reverse('assessment_media')
        response = self.client.get(url, {'q': 'ДРОБИ', 'subject': 'Математика', 'grade': '6 класс', 'format': 'online'})
        self.assertEqual(list(response.context['page_obj']), [self.original])
        self.assertEqual(self.client.get(url, {'format': 'file'}).context['page_obj'].paginator.count, 1)
        self.assertEqual(self.client.get(url, {'q': 'ничего'}).context['page_obj'].paginator.count, 0)
        for index in range(13):
            Assessment.objects.create(owner=self.author, title=f'Работа {index}', subject='Тест', grade='5',
                is_shared=True, shared_at=timezone.now())
        page = self.client.get(url, {'page': 2, 'sort': 'title'})
        self.assertEqual(page.context['page_obj'].number, 2)
        self.assertEqual(page.context['query_string'], 'sort=title')
        self.assertEqual(self.client.get(url, {'page': 'invalid'}).status_code, 200)

    def test_file_only_upload_and_copy_remain_available_after_unpublish(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            response = self.client.post(reverse('assessment_create'), {
                'title': 'Готовый PDF', 'subject': 'Физика', 'grade': '8', 'duration': 40, 'is_shared': 'on',
                'file': SimpleUploadedFile('ready.pdf', b'%PDF-1.4\nshared assessment'),
                'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 0,
                'questions-0-kind': 'text', 'questions-0-points': 1,
            })
            item = Assessment.objects.get(title='Готовый PDF')
            self.assertRedirects(response, reverse('assessment_detail', args=[item.pk]))
            self.assertTrue(item.is_shared)
            self.assertFalse(item.questions.exists())
            self.assertEqual(self.client.post(reverse('assessment_launch', args=[item.pk]), {'group': '8 А'}).status_code, 400)
            self.assertFalse(item.rooms.exists())
            file_url = reverse('assessment_file', args=[item.pk])
            self.assertEqual(Client().get(file_url).status_code, 404)
            self.client.force_login(self.colleague)
            response = self.client.get(file_url)
            self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.4\nshared assessment')
            self.client.post(reverse('assessment_copy', args=[item.pk]))
            copy = Assessment.objects.get(owner=self.colleague)
            self.client.force_login(self.author)
            self.client.post(reverse('assessment_share', args=[item.pk]), {'action': 'unpublish'})
            self.client.force_login(self.colleague)
            self.assertEqual(self.client.get(file_url).status_code, 404)
            response = self.client.get(reverse('assessment_file', args=[copy.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.4\nshared assessment')

    def test_publication_timestamp_can_be_changed_in_editor(self):
        item = Assessment.objects.create(owner=self.author, title='Черновик', subject='Физика', grade='8')
        question = Question.objects.create(assessment=item, prompt='Вопрос', kind='text')
        data = {'title': item.title, 'subject': item.subject, 'grade': item.grade, 'duration': 40,
            'is_shared': 'on', 'questions-TOTAL_FORMS': 1, 'questions-INITIAL_FORMS': 1,
            'questions-0-id': question.pk, 'questions-0-prompt': question.prompt,
            'questions-0-kind': 'text', 'questions-0-points': 1}
        url = reverse('assessment_edit', args=[item.pk])
        self.assertEqual(self.client.post(url, data).status_code, 302)
        item.refresh_from_db()
        self.assertTrue(item.is_shared)
        self.assertIsNotNone(item.shared_at)
        del data['is_shared']
        self.client.post(url, data)
        item.refresh_from_db()
        self.assertFalse(item.is_shared)
        self.assertIsNone(item.shared_at)
