import json
import uuid
from io import BytesIO
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from library.models import User
from .documents import example_docx, read_docx
from .forms import AnswersForm, AssessmentForm, QuestionForm
from .models import Assessment, Question, StudioDraft, AssessmentFolder
from .drafts import claim_guest_draft, accessible_drafts, get_draft, draft_data
from .services import answer_matches
from .task_bank import TASKS, BANK, SUBJECTS, question_data

DEMO_IDS = ['m-add-1', 'm-sub-3', 'r-read-1', 'l-order-2']


def player_rows(item, form):
    rows = []
    for question in item.questions.all():
        rows.append(question_row(question, form[f'q_{question.pk}']))
    return rows


def question_row(question, field):
    scene = question.scene or {}
    left = scene.get('left', 0)
    right = scene.get('right', 0)
    return {'question': question, 'field': field, 'scene': scene,
        'left_objects': [{'number': i + 1, 'removed': scene.get('kind') == 'takeaway' and i >= left - right} for i in range(left)],
        'right_objects': range(1, right + 1) if scene.get('kind') in ('addition', 'compare') else []}


def json_payload(request):
    if len(request.body) > 512 * 1024:
        raise ValidationError('Слишком много данных. В работе может быть до 100 заданий.')
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError) as exc:
        raise ValidationError('Не удалось прочитать данные. Обновите страницу и попробуйте ещё раз.') from exc
    if not isinstance(data, dict):
        raise ValidationError('Некорректный формат работы.')
    return data


@never_cache
def studio(request):
    if not request.user.is_authenticated and not request.session.session_key:
        request.session.create()
    if request.GET.get('new') == '1' and not request.user.is_authenticated and accessible_drafts(request).exists():
        return redirect(reverse('login')+'?'+urlencode({'next':request.get_full_path()}))
    claim_guest_draft(request)
    draft = None
    if request.GET.get('new') != '1':
        draft_id = request.GET.get('draft') or request.session.get('studio_current_draft')
        if request.GET.get('draft'):
            draft = get_draft(request, draft_id)
        elif draft_id:
            draft = accessible_drafts(request).filter(pk=draft_id).first()
        if draft is None:
            draft = accessible_drafts(request).first()
    else:
        request.session.pop('studio_current_draft', None)
    if draft:
        request.session['studio_current_draft'] = str(draft.pk)
        if not request.user.is_authenticated:
            request.session['studio_guest_draft'] = str(draft.pk)
    return render(request, 'assessments/studio.html', {'bank': TASKS, 'bank_count': len(TASKS), 'subjects': SUBJECTS,
        'initial_draft': draft_data(draft) if draft else None,
        'folders': request.user.assessment_folders.all() if request.user.is_authenticated else []})


@login_required
@require_POST
@never_cache
def import_word(request):
    file = request.FILES.get('file')
    if not file or file.size > 5 * 1024 * 1024:
        return JsonResponse({'error': 'Выберите DOCX до 5 МБ.'}, status=400)
    try:
        result = read_docx(file)
    except ValidationError as exc:
        return JsonResponse({'error': ' '.join(exc.messages)}, status=400)
    return JsonResponse(result)


def word_example(request):
    return FileResponse(BytesIO(example_docx()), as_attachment=True, filename='orbita-example.docx',
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')


@login_required
@require_POST
@never_cache
def build(request):
    try:
        data = json_payload(request)
        claim_guest_draft(request)
        key = uuid.UUID(str(data.get('draft_id') or data.get('creation_key', '')))
        tasks = data.get('tasks')
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 100:
            raise ValidationError('Выберите от 1 до 100 заданий.')
        metadata = {field: data.get(field, '') for field in ('title', 'subject', 'grade', 'instructions')}
        if not all(isinstance(value, str) for value in metadata.values()):
            raise ValidationError('Название, предмет, класс и инструкция должны быть текстом.')
        metadata.update(duration=data.get('duration', 40), presentation='journey',
            untimed=data.get('untimed') is True, is_shared=False)
        form = AssessmentForm(metadata)
        if not form.is_valid():
            return JsonResponse({'error': 'Проверьте сведения о работе.', 'fields': form.errors.get_json_data()}, status=400)
        questions = []
        for index, task in enumerate(tasks):
            if not isinstance(task, dict):
                raise ValidationError(f'Некорректное задание {index + 1}.')
            scene = task.get('scene') or {}
            if not isinstance(scene, dict):
                raise ValidationError(f'Некорректная сцена в задании {index + 1}.')
            options = task.get('options', [])
            if not isinstance(options, list) or not all(isinstance(option, str) for option in options):
                raise ValidationError(f'Варианты в задании {index + 1} должны быть строками.')
            values = {field: task.get(field, '') for field in ('prompt', 'kind', 'correct_answer', 'hint')}
            if not all(isinstance(value, str) for value in values.values()) or len(values['prompt']) > 10000:
                raise ValidationError(f'Проверьте текст задания {index + 1}.')
            values.update(options='\n'.join(options), points=task.get('points', 1),
                visual_kind=scene.get('kind', ''), visual_left=scene.get('left'),
                visual_right=scene.get('right'), visual_symbol=scene.get('symbol', 'star'))
            question = QuestionForm(values)
            if not question.is_valid():
                return JsonResponse({'error': f'Проверьте задание {index + 1}.',
                    'question': index, 'fields': question.errors.get_json_data()}, status=400)
            questions.append(question.save(commit=False))
        with transaction.atomic():
            # Serializes retries from the same account, including a lost response.
            User.objects.select_for_update().get(pk=request.user.pk)
            existing = Assessment.objects.filter(creation_key=key).first()
            if existing:
                if existing.owner_id != request.user.pk:
                    raise ValidationError('Ключ сохранения уже использован. Обновите страницу.')
                item = existing
            else:
                draft = get_draft(request, data['draft_id'], lock=True) if data.get('draft_id') else None
                if draft and (type(data.get('draft_revision')) is not int or data['draft_revision'] != draft.revision):
                    return JsonResponse({'error': 'Черновик изменён в другом окне. Обновите страницу перед сохранением.', 'conflict': True}, status=409)
                item = form.save(commit=False)
                item.owner = request.user
                folder_id = data.get('folder')
                if folder_id not in (None, ''):
                    if type(folder_id) is not int:
                        raise ValidationError('Выберите папку из списка.')
                    item.folder = get_object_or_404(AssessmentFolder, pk=folder_id, owner=request.user)
                item.creation_key = key
                item.save()
                for index, question in enumerate(questions):
                    question.assessment = item
                    question.order = index
                Question.objects.bulk_create(questions)
                if draft:
                    completed_draft_id = str(draft.pk)
                    draft.delete()
                    if request.session.get('studio_current_draft') == completed_draft_id:
                        request.session.pop('studio_current_draft', None)
        return JsonResponse({'url': reverse('assessment_detail', args=[item.pk]), 'preview_url': reverse('assessment_preview', args=[item.pk])})
    except IntegrityError:
        return JsonResponse({'error': 'Ключ сохранения уже использован. Обновите страницу.'}, status=409)
    except (ValidationError, ValueError, TypeError, AttributeError) as exc:
        message = ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Не удалось сохранить работу. Проверьте поля и попробуйте ещё раз.'
        return JsonResponse({'error': message}, status=400)


@login_required
@never_cache
def preview(request, pk):
    item = get_object_or_404(Assessment.objects.prefetch_related('questions'), pk=pk, owner=request.user)
    form = AnswersForm(questions=list(item.questions.all()), journey=True)
    return render(request, 'assessments/player.html', {'item': item, 'form': form,
        'rows': player_rows(item, form), 'preview': True})


@never_cache
def demo(request):
    questions = [Question(pk=index + 1, **question_data(BANK[key])) for index, key in enumerate(DEMO_IDS)]
    form = AnswersForm(questions=questions, journey=True)
    rows = [question_row(question, form[f'q_{question.pk}']) for question in questions]
    for row, key in zip(rows, DEMO_IDS):
        row['demo_id'] = key
    item = Assessment(title='Маленькая экспедиция', subject='Открываем мир', grade='Начальная школа',
        instructions='Пройди четыре маленьких шага. Можно возвращаться, брать подсказки и отключать движение.', untimed=True)
    return render(request, 'assessments/player.html', {'item': item, 'form': form, 'rows': rows, 'preview': True, 'demo': True})


@require_POST
@never_cache
def demo_check(request):
    try:
        data = json_payload(request)
        key, answer = data.get('id'), data.get('answer')
        if key not in DEMO_IDS or not isinstance(answer, str) or len(answer) > 10000:
            raise ValidationError('Выберите ответ в текущем задании.')
        task = BANK[key]
        correct = answer_matches(task['kind'], answer, task['correct_answer'])
        return JsonResponse({'correct': correct, 'message': 'Получилось! Можно идти дальше.' if correct else 'Пока не совпало. Посмотри на условие и попробуй ещё раз.'})
    except (ValidationError, TypeError) as exc:
        return JsonResponse({'error': ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Проверьте ответ.'}, status=400)
