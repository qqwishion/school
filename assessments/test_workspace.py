import copy
import json
import uuid
from io import StringIO
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Assessment, AssessmentFolder, StudioDraft, Question, Room, Attempt, Answer
from .task_bank import BANK


class WorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(email='workspace-owner@example.test',first_name='Учитель')
        cls.other = get_user_model().objects.create_user(email='workspace-other@example.test',first_name='Коллега')
        cls.folder = AssessmentFolder.objects.create(owner=cls.owner,name='Наш класс')
        cls.foreign_folder = AssessmentFolder.objects.create(owner=cls.other,name='Личная папка коллеги')
        cls.work = Assessment.objects.create(owner=cls.owner,title='Сложение и счёт',subject='Математика',grade='1 класс',duration=40)
        cls.question = Question.objects.create(assessment=cls.work,prompt='Два плюс три?',kind='short',correct_answer='5',points=2)

    def setUp(self):
        self.client.force_login(self.owner)

    def payload(self):
        return {'title':'Занятие по звёздам','subject':'Математика','grade':'1 класс','duration':40,
            'untimed':True,'instructions':'Считай в своём темпе.','folder':None,
            'tasks':[copy.deepcopy(BANK['m-add-1'])]}

    def save_draft(self, client=None, **changes):
        return (client or self.client).post(reverse('studio_draft_save'),
            json.dumps({'payload':self.payload(),**changes}),content_type='application/json')

    def test_private_draft_round_trip_and_version_conflict(self):
        response = self.save_draft()
        self.assertEqual(response.status_code,200)
        first = response.json()
        saved = self.payload()
        saved['title'] = 'Уточнённое название'
        response = self.save_draft(id=first['id'],revision=first['revision'],payload=saved)
        self.assertEqual(response.json()['revision'],2)
        stale = self.save_draft(id=first['id'],revision=1)
        self.assertEqual(stale.status_code,409)
        self.assertTrue(stale.json()['conflict'])
        self.assertEqual(StudioDraft.objects.get(pk=first['id']).payload['title'],saved['title'])
        page = self.client.get(reverse('assessment_studio'),{'draft':first['id']})
        self.assertEqual(page.context['initial_draft']['payload']['title'],saved['title'])
        other = Client()
        other.force_login(self.other)
        self.assertEqual(other.get(reverse('assessment_studio'),{'draft':first['id']}).status_code,404)
        self.assertEqual(self.save_draft(other,id=first['id'],revision=2).status_code,404)

    def test_guest_draft_belongs_to_session_and_survives_login(self):
        guest, stranger = Client(), Client()
        saved = self.save_draft(guest).json()
        self.assertIsNone(StudioDraft.objects.get(pk=saved['id']).owner_id)
        self.assertEqual(stranger.get(reverse('assessment_studio'),{'draft':saved['id']}).status_code,404)
        self.assertEqual(self.save_draft(stranger,id=saved['id'],revision=1).status_code,404)
        guest.force_login(self.owner)
        page = guest.get(reverse('assessment_studio'))
        self.assertEqual(page.context['initial_draft']['id'],saved['id'])
        self.assertEqual(StudioDraft.objects.get(pk=saved['id']).owner_id,self.owner.pk)
        self.assertNotIn('studio_guest_draft',guest.session)

    def test_partial_word_question_can_be_drafted_but_not_built(self):
        data = self.payload()
        data['tasks'][0].update(kind='short',correct_answer='')
        saved = self.save_draft(payload=data).json()
        response = self.client.post(reverse('assessment_build'),json.dumps({**data,
            'creation_key':saved['id'],'draft_id':saved['id'],'draft_revision':1}),content_type='application/json')
        self.assertEqual(response.status_code,400)
        self.assertTrue(StudioDraft.objects.filter(pk=saved['id']).exists())
        self.assertEqual(Assessment.objects.filter(owner=self.owner).count(),1)

    def test_build_consumes_draft_and_retry_remains_idempotent(self):
        data = self.payload()
        data['folder'] = self.folder.pk
        saved = self.save_draft(payload=data).json()
        body = json.dumps({**data,'creation_key':saved['id'],'draft_id':saved['id'],'draft_revision':1})
        response = self.client.post(reverse('assessment_build'),body,content_type='application/json')
        self.assertEqual(response.status_code,200)
        self.assertFalse(StudioDraft.objects.filter(pk=saved['id']).exists())
        work = Assessment.objects.get(creation_key=saved['id'])
        self.assertEqual(work.folder,self.folder)
        self.assertEqual(self.client.post(reverse('assessment_build'),body,content_type='application/json').json(),response.json())
        self.assertEqual(Assessment.objects.filter(creation_key=saved['id']).count(),1)

    def test_stale_draft_cannot_be_built_over_a_newer_edit(self):
        saved = self.save_draft().json()
        self.save_draft(id=saved['id'],revision=1)
        response = self.client.post(reverse('assessment_build'),json.dumps({**self.payload(),
            'draft_id':saved['id'],'creation_key':saved['id'],'draft_revision':1}),content_type='application/json')
        self.assertEqual(response.status_code,409)
        self.assertFalse(Assessment.objects.filter(creation_key=saved['id']).exists())

    def test_draft_limits_validate_data_and_preserve_existing_work(self):
        for field,value in [('title','x'*151),('duration',True),('tasks',[{}]),('folder',self.foreign_folder.pk)]:
            data = self.payload()
            data[field] = value
            self.assertEqual(self.save_draft(payload=data).status_code,400)
        StudioDraft.objects.bulk_create([StudioDraft(owner=self.owner,payload={}) for _ in range(20)])
        self.assertEqual(self.save_draft().status_code,409)
        self.assertEqual(self.owner.studio_drafts.count(),20)
        existing = self.owner.studio_drafts.first()
        self.assertEqual(self.save_draft(id=str(existing.pk),revision=1).status_code,200)

    def test_old_guest_drafts_expire_without_deleting_accounts_drafts(self):
        old = StudioDraft.objects.create(payload={})
        private = StudioDraft.objects.create(owner=self.owner,payload={})
        StudioDraft.objects.filter(pk__in=[old.pk,private.pk]).update(updated_at=timezone.now()-timedelta(days=2))
        self.assertEqual(self.save_draft(Client()).status_code,200)
        self.assertFalse(StudioDraft.objects.filter(pk=old.pk).exists())
        self.assertTrue(StudioDraft.objects.filter(pk=private.pk).exists())

    def test_draft_write_requires_post_and_csrf(self):
        self.assertEqual(self.client.get(reverse('studio_draft_save')).status_code,405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse('studio_draft_save'),
            json.dumps({'payload':self.payload()}),content_type='application/json').status_code,403)

    def test_draft_delete_is_owner_only_and_post_only(self):
        draft = self.save_draft().json()
        url = reverse('studio_draft_delete',args=[draft['id']])
        self.assertEqual(self.client.get(url).status_code,405)
        stranger = Client()
        stranger.force_login(self.other)
        self.assertEqual(stranger.post(url).status_code,404)
        self.assertContains(self.client.post(url),'Удалить черновик?')
        self.assertTrue(StudioDraft.objects.filter(pk=draft['id']).exists())
        self.client.post(url,{'confirm':'1'})
        self.assertFalse(StudioDraft.objects.filter(pk=draft['id']).exists())

    def test_folder_names_are_unique_with_cyrillic_case_and_spaces(self):
        self.client.post(reverse('assessment_folder_create'),{'name':'  Чтение   вместе  '})
        self.client.post(reverse('assessment_folder_create'),{'name':'ЧТЕНИЕ ВМЕСТЕ'})
        self.assertEqual(self.owner.assessment_folders.filter(name_key='чтение вместе').count(),1)
        folder = self.owner.assessment_folders.get(name_key='чтение вместе')
        self.assertEqual(folder.name,'Чтение вместе')

    def test_move_and_delete_folder_keep_works_and_private_folders_private(self):
        move = reverse('assessment_folder_move',args=[self.work.pk])
        self.assertEqual(self.client.post(move,{'folder':self.foreign_folder.pk}).status_code,404)
        self.client.post(move,{'folder':self.folder.pk})
        self.work.refresh_from_db()
        self.assertEqual(self.work.folder,self.folder)
        self.client.post(reverse('assessment_folder_delete',args=[self.folder.pk]))
        self.work.refresh_from_db()
        self.assertIsNone(self.work.folder)
        self.assertEqual(self.work.questions.get(),self.question)
        self.assertEqual(self.client.get(reverse('assessments'),{'folder':self.foreign_folder.pk}).status_code,404)

    def test_dashboard_search_combines_folder_and_owner_filter(self):
        self.work.folder = self.folder
        self.work.save()
        Assessment.objects.create(owner=self.other,title=self.work.title,subject=self.work.subject,grade='1',duration=40)
        response = self.client.get(reverse('assessments'),{'q':'СЛОЖЕНИЕ','folder':self.folder.pk})
        self.assertEqual(list(response.context['items']),[self.work])
        self.assertEqual(response.context['filtered_count'],1)
        self.assertEqual(list(self.client.get(reverse('assessments'),{'q':'несуществующее'}).context['items']),[])

    def test_model_rejects_foreign_folder(self):
        self.work.folder = self.foreign_folder
        with self.assertRaises(ValidationError):
            self.work.full_clean()

    def test_guest_can_resume_but_needs_login_for_a_second_draft(self):
        guest = Client()
        guest.get(reverse('assessment_studio'))
        first = self.save_draft(guest).json()
        self.assertEqual(StudioDraft.objects.get(pk=first['id']).guest_session,guest.session.session_key)
        self.assertEqual(guest.get(reverse('assessment_studio'),{'new':'1'}).status_code,302)
        self.assertEqual(guest.get(reverse('assessment_studio')).context['initial_draft']['id'],first['id'])

    def test_dashboard_renders_draft_summary_without_question_bodies(self):
        data = self.payload()
        data['tasks'][0]['prompt'] = 'Этот текст не нужен в карточке черновика'
        self.save_draft(payload=data)
        page = self.client.get(reverse('assessments'))
        self.assertContains(page,data['title'])
        self.assertNotContains(page,data['tasks'][0]['prompt'])
        self.assertContains(page,'1 заданий')

    def test_owner_worksheet_and_answer_key_are_private_downloads(self):
        url = reverse('assessment_worksheet',args=[self.work.pk])
        stranger = Client()
        stranger.force_login(self.other)
        self.work.is_shared = True
        self.work.save()
        self.assertEqual(stranger.get(url).status_code,404)
        self.assertEqual(Client().get(url).status_code,302)
        for query,filename in [({},'worksheet.pdf'),({'answers':'1'},'answers.pdf')]:
            response = self.client.get(url,query)
            self.assertEqual(response.status_code,200)
            self.assertIn(filename,response['Content-Disposition'])
            self.assertIn('no-store',response['Cache-Control'])
            self.assertTrue(b''.join(response.streaming_content).startswith(b'%PDF-'))

    def test_live_room_state_is_owner_only_and_counts_saved_answers(self):
        room = Room.objects.create(assessment=self.work,group='Наш класс')
        active = Attempt.objects.create(room=room,participant='Ученик без ответа')
        Answer.objects.create(attempt=active,question=self.question,text='')
        finished = Attempt.objects.create(room=room,participant='Сданная работа',submitted_at=timezone.now())
        Answer.objects.create(attempt=finished,question=self.question,text='5',score=2)
        pending = Attempt.objects.create(room=room,participant='На проверке',submitted_at=timezone.now())
        Answer.objects.create(attempt=pending,question=self.question,text='Решение',score=None)
        url = reverse('assessment_room_state',args=[room.pk])
        data = self.client.get(url).json()
        self.assertEqual((data['active'],data['submitted'],data['pending'],data['checked']),(1,2,1,1))
        self.assertEqual(data['mean_percent'],100)
        self.assertEqual(data['attempts'][0]['answered'],0)
        self.assertEqual(data['questions'][0]['graded'],1)
        self.assertEqual(data['questions'][0]['full'],1)
        self.assertNotIn('correct_answer',json.dumps(data))
        stranger = Client()
        stranger.force_login(self.other)
        self.assertEqual(stranger.get(url).status_code,404)
        self.assertEqual(Client().get(url).status_code,302)
        self.assertEqual(self.client.post(url).status_code,405)

    def test_live_room_zero_scores_are_a_real_zero_percent(self):
        room = Room.objects.create(assessment=self.work,group='Проверка нуля')
        done = Attempt.objects.create(room=room,participant='Работа',submitted_at=timezone.now())
        Answer.objects.create(attempt=done,question=self.question,text='4',score=0)
        self.assertEqual(self.client.get(reverse('assessment_room_state',args=[room.pk])).json()['mean_percent'],0)
        self.assertContains(self.client.get(reverse('assessment_room',args=[room.pk])),'0%')

    def test_word_review_pool_is_preserved_before_any_question_is_selected(self):
        data = self.payload()
        data['imported'] = data['tasks']
        data['tasks'] = []
        data['imported'][0]['correct_answer'] = ''
        saved = self.save_draft(payload=data).json()
        reloaded = self.client.get(reverse('assessment_studio'),{'draft':saved['id']}).context['initial_draft']['payload']
        self.assertEqual(reloaded['tasks'],[])
        self.assertEqual(reloaded['imported'][0]['correct_answer'],'')
        self.assertEqual(len(reloaded['imported']),1)

    def test_old_forms_keep_an_existing_folder_when_no_folder_field_is_posted(self):
        self.work.folder = self.folder
        self.work.save()
        from .forms import AssessmentForm
        form = AssessmentForm({'title':self.work.title,'subject':'Математика','grade':'1 класс','duration':40},instance=self.work)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.save().folder,self.folder)

    def test_maintenance_expires_only_inactive_guest_drafts(self):
        expired = StudioDraft.objects.create(payload=self.payload())
        recent = StudioDraft.objects.create(payload=self.payload())
        personal = StudioDraft.objects.create(owner=self.owner,payload=self.payload())
        StudioDraft.objects.filter(pk__in=[expired.pk,personal.pk]).update(
            updated_at=timezone.now()-timedelta(days=2))
        call_command('cleanup_workspace',stdout=StringIO())
        self.assertFalse(StudioDraft.objects.filter(pk=expired.pk).exists())
        self.assertTrue(StudioDraft.objects.filter(pk=recent.pk).exists())
        self.assertTrue(StudioDraft.objects.filter(pk=personal.pk).exists())

    def test_first_save_retry_after_lost_response_does_not_duplicate_or_overwrite(self):
        creation_key = str(uuid.uuid4())
        first = self.save_draft(creation_key=creation_key).json()
        retry = self.save_draft(creation_key=creation_key)
        self.assertEqual(retry.status_code,200)
        self.assertEqual(retry.json()['id'],first['id'])
        self.assertEqual(self.owner.studio_drafts.count(),1)
        changed = self.payload()
        changed['title'] = 'Changed before the acknowledgement arrived'
        conflict = self.save_draft(creation_key=creation_key,payload=changed)
        self.assertEqual(conflict.status_code,409)
        self.assertEqual(conflict.json()['id'],first['id'])
        self.assertEqual(StudioDraft.objects.get(pk=first['id']).payload['title'],self.payload()['title'])
        stranger = Client()
        stranger.force_login(self.other)
        self.assertEqual(self.save_draft(stranger,creation_key=creation_key).status_code,404)

    def test_cabinet_pages_do_not_repeat_works_with_the_same_creation_time(self):
        created = Assessment.objects.bulk_create([
            Assessment(owner=self.owner,title=f'Page item {index}',subject='Math',grade='1',duration=40)
            for index in range(14)])
        Assessment.objects.filter(owner=self.owner).update(created_at=timezone.now())
        first = list(self.client.get(reverse('assessments')).context['items'])
        second = list(self.client.get(reverse('assessments'),{'page':'2'}).context['items'])
        self.assertEqual(len(first),12)
        self.assertEqual(len(second),3)
        self.assertEqual(len({item.pk for item in first+second}),15)
        self.assertEqual(first[0].pk,created[-1].pk)
