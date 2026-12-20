import csv
from pathlib import Path
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction, connection
from django.db.models import Count, Q, F, Func, IntegerField, prefetch_related_objects
from django.db.models.functions import Collate, Lower
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST, require_GET

from .forms import AssessmentForm, AnswersForm, JoinForm, QuestionFormSet, ReviewForm, RoomForm, MediaFilterForm
from .models import Answer, Assessment, Attempt, Question, Room, AssessmentFolder
from .drafts import claim_guest_draft
from .insights import room_summary
from .services import finish_attempt
from .studio_views import player_rows


def owned(request, pk, lock=False):
    queryset = Assessment.objects.select_for_update() if lock else Assessment.objects
    return get_object_or_404(queryset, pk=pk, owner=request.user)


def owned_room(request, pk, lock=False):
    queryset = Room.objects.select_for_update() if lock else Room.objects
    return get_object_or_404(queryset, pk=pk, assessment__owner=request.user)


def student_attempt(request, pk):
    if str(pk) not in request.session.get('assessment_attempts', {}).values():
        raise Http404
    return get_object_or_404(Attempt.objects.select_related('room__assessment'), pk=pk)


@never_cache
def dashboard(request):
    if not request.user.is_authenticated:
        return render(request, 'assessments/welcome.html', {
            'shared_count': Assessment.objects.filter(is_shared=True).count()})
    claim_guest_draft(request)
    all_items = Assessment.objects.filter(owner=request.user)
    items = all_items.select_related('folder').annotate(question_count=Count('questions', distinct=True))
    query = request.GET.get('q','').strip()[:150]
    if query:
        if connection.vendor == 'postgresql':
            items = items.alias(
                search_title=Lower(Collate('title', 'und-x-icu')),
                search_subject=Lower(Collate('subject', 'und-x-icu')),
                search_grade=Lower(Collate('grade', 'und-x-icu')),
            ).filter(Q(search_title__contains=query.lower()) |
                     Q(search_subject__contains=query.lower()) |
                     Q(search_grade__contains=query.lower()))
        else:
            matches = [pk for pk,title,subject,grade in all_items.values_list('pk','title','subject','grade')
                if query.casefold() in f'{title} {subject} {grade}'.casefold()]
            items = items.filter(pk__in=matches)
    folders = request.user.assessment_folders.annotate(work_count=Count('works'))
    folder_id = request.GET.get('folder','')
    selected_folder = None
    if folder_id == 'none':
        items = items.filter(folder__isnull=True)
    elif folder_id:
        if not folder_id.isdecimal():
            raise Http404
        selected_folder = get_object_or_404(folders,pk=folder_id)
        items = items.filter(folder=selected_folder)
    tabs = [{'name':'Все работы','url':reverse('assessments')+('?' + urlencode({'q':query}) if query else ''),'active':not folder_id},
        {'name':'Без папки','url':'?'+urlencode({'q':query,'folder':'none'}),'active':folder_id=='none'}]
    tabs.extend({'name':folder.name,'url':'?'+urlencode({'q':query,'folder':folder.pk}),
        'active':str(folder.pk)==folder_id,'count':folder.work_count} for folder in folders)
    page = Paginator(items.order_by('-created_at','-pk'),12).get_page(request.GET.get('page'))
    drafts = request.user.studio_drafts.annotate(draft_title=F('payload__title'),
        task_count=Func(F('payload__tasks'),function='jsonb_array_length' if connection.vendor=='postgresql' else 'json_array_length',
            output_field=IntegerField())).defer('payload')
    return render(request, 'assessments/dashboard.html', {'items':page.object_list,'page_obj':page,
        'workspace_query':urlencode({'q':query,'folder':folder_id}),'query':query,
        'folder_tabs':tabs, 'selected_folder':selected_folder,'folder_filter':folder_id,
        'drafts':drafts, 'filtered_count':items.count(),
        'work_count':all_items.count(), 'shared_count':all_items.filter(is_shared=True).count(),
        'open_count': Room.objects.filter(assessment__owner=request.user, is_open=True).count()})


@never_cache
def media_library(request):
    items = Assessment.objects.filter(is_shared=True).select_related('owner').annotate(question_count=Count('questions'))
    form = MediaFilterForm(request.GET)
    form.is_valid()
    data = form.cleaned_data
    query = data.get('q', '').strip().casefold()
    # casefold also handles Cyrillic in SQLite; this library is intentionally small.
    if query:
        matches = [item.pk for item in items if query in f'{item.title} {item.subject} {item.grade}'.casefold()]
        items = items.filter(pk__in=matches)
    for field in ('subject', 'grade'):
        if data.get(field):
            items = items.filter(**{field: data[field]})
    if data.get('format') == 'file':
        items = items.exclude(file='')
    elif data.get('format') == 'online':
        items = items.filter(question_count__gt=0)
    ordering = ['title', 'pk'] if data.get('sort') == 'title' else ['-shared_at', '-pk']
    page = Paginator(items.order_by(*ordering), 12).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'assessments/media.html', {'form': form, 'page_obj': page,
        'query_string': params.urlencode()})


@never_cache
def media_detail(request, pk):
    item = get_object_or_404(Assessment.objects.select_related('owner'), pk=pk, is_shared=True)
    return render(request, 'assessments/media_detail.html', {'item': item})


@login_required
@require_POST
def share_assessment(request, pk):
    with transaction.atomic():
        item = owned(request, pk, lock=True)
        action = request.POST.get('action')
        if action not in ('publish', 'unpublish'):
            return HttpResponse('Неизвестное действие.', status=400)
        if action == 'publish' and not item.file and not item.questions.exists():
            messages.error(request, 'Сначала добавьте файл или вопросы.')
        else:
            item.is_shared = action == 'publish'
            item.shared_at = (item.shared_at or timezone.now()) if item.is_shared else None
            item.save(update_fields=['is_shared', 'shared_at'])
            messages.success(request, 'Работа опубликована в общей медиатеке.' if item.is_shared
                else 'Работа снята с публикации. Уже созданные копии остаются у других учителей.')
    return redirect('assessment_detail', pk=pk)


@login_required
@never_cache
def edit(request, pk=None):
    with transaction.atomic():
        item = owned(request, pk, lock=True) if pk else Assessment(owner=request.user)
        if pk and item.rooms.exists():
            messages.info(request, 'Работа уже проводилась. Вопросы и ключи сохранены для достоверности результатов.')
            return redirect('assessment_detail', pk=item.pk)
        form = AssessmentForm(request.POST if request.method == 'POST' else None, request.FILES or None,
            instance=item, initial={'is_shared': request.GET.get('share') == '1'} if not pk else None)
        questions = QuestionFormSet(request.POST if request.method == 'POST' else None, instance=item, prefix='questions')
        if request.method == 'POST':
            valid_form, valid_questions = form.is_valid(), questions.is_valid()
            if valid_form and valid_questions:
                item = form.save(commit=False)
                item.shared_at = (item.shared_at or timezone.now()) if item.is_shared else None
                item.save()
                questions.instance = item
                entries = questions.save(commit=False)
                for deleted in questions.deleted_objects:
                    deleted.delete()
                for entry in entries:
                    entry.save()
                # Preserve visible form order, including unchanged entries.
                for index, question_form in enumerate(questions.forms):
                    if question_form.instance.pk and not question_form.cleaned_data.get('DELETE'):
                        question_form.instance.order = index
                        question_form.instance.save(update_fields=['order'])
                messages.success(request, 'Контрольная сохранена на сайте.' +
                    (' Работа доступна в общей медиатеке.' if item.is_shared else ' Она доступна в вашем кабинете.'))
                return redirect('assessment_detail', pk=item.pk)
    return render(request, 'assessments/edit.html', {'form': form, 'questions': questions, 'item': item})


@login_required
@never_cache
def overview(request, pk):
    item = owned(request, pk)
    prefetch_related_objects([item], 'questions')
    return render(request, 'assessments/detail.html', {'item': item, 'room_form': RoomForm(), 'rooms': item.rooms.all(),
        'folders':request.user.assessment_folders.all()})


@login_required
@require_POST
def copy_assessment(request, pk):
    with transaction.atomic():
        original = get_object_or_404(Assessment.objects.select_for_update(), pk=pk)
        if original.owner_id != request.user.pk and not original.is_shared:
            raise Http404
        copy = Assessment.objects.create(owner=request.user, title=(original.title[:140] + ' · копия'),
            subject=original.subject, grade=original.grade, duration=original.duration,
            instructions=original.instructions, file=original.file.name,
            presentation=original.presentation, untimed=original.untimed,
            folder=original.folder if original.owner_id==request.user.pk else None)
        Question.objects.bulk_create([Question(assessment=copy, order=q.order, prompt=q.prompt,
            kind=q.kind, options=q.options, correct_answer=q.correct_answer, points=q.points, scene=q.scene, hint=q.hint)
            for q in original.questions.all()])
    messages.success(request, 'Создана копия. Измените задания перед новым проведением.')
    return redirect('assessment_edit', pk=copy.pk)


@login_required
@require_POST
def launch(request, pk):
    with transaction.atomic():
        item = owned(request, pk, lock=True)
        form = RoomForm(request.POST)
        if form.is_valid() and item.questions.exists():
            room = form.save(commit=False)
            room.assessment = item
            room.save()
            return redirect('assessment_room', pk=room.pk)
        if not item.questions.exists():
            form.add_error(None, 'Добавьте вопросы или поля ответов перед проведением онлайн. Для этого создайте копию или отредактируйте работу.')
    return render(request, 'assessments/detail.html', {'item': item, 'room_form': form, 'rooms': item.rooms.all()}, status=400)


@never_cache
def join(request):
    form = JoinForm(request.POST if request.method == 'POST' else None, initial={'code': request.GET.get('code', '')})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            room = Room.objects.select_for_update().filter(code=form.cleaned_data['code'], is_open=True).first()
            if room is None:
                form.add_error('code', 'Код не найден или приём работ уже завершён. Проверьте код у учителя.')
            else:
                attempts = request.session.get('assessment_attempts', {})
                previous = attempts.get(str(room.pk))
                if previous and Attempt.objects.filter(pk=previous, room=room).exists():
                    return redirect('assessment_work', pk=previous)
                attempt = Attempt.objects.create(room=room, participant=form.cleaned_data['participant'])
                Answer.objects.bulk_create([Answer(attempt=attempt, question=q) for q in room.assessment.questions.all()])
                attempts[str(room.pk)] = str(attempt.pk)
                request.session['assessment_attempts'] = attempts
                return redirect('assessment_work', pk=attempt.pk)
    return render(request, 'assessments/join.html', {'form': form})


def persist_answers(attempt, form):
    answers = list(attempt.answers.all())
    for answer in answers:
        answer.text = form.cleaned_data[f'q_{answer.question_id}']
    Answer.objects.bulk_update(answers, ['text'])
    attempt.version += 1
    attempt.save(update_fields=['version'])


def stale_version(request, attempt):
    supplied = request.POST.get('version')
    return supplied is not None and supplied != str(attempt.version)


@never_cache
def work(request, pk):
    attempt = student_attempt(request, pk)
    with transaction.atomic():
        room = Room.objects.select_for_update().get(pk=attempt.room_id)
        attempt = Attempt.objects.select_related('room__assessment').get(pk=pk)
        if not attempt.submitted_at and attempt.expired:
            finish_attempt(attempt)
        if attempt.submitted_at:
            return render(request, 'assessments/submitted.html', {'attempt': attempt,
                'answered_count':attempt.answers.exclude(text='').count(),'question_total':room.assessment.questions.count()})
        initial = {f'q_{a.question_id}': a.text for a in attempt.answers.all()}
        form = AnswersForm(request.POST if request.method == 'POST' else None,
            questions=list(room.assessment.questions.all()), initial=initial, journey=room.assessment.presentation == 'journey')
        if request.method == 'POST' and form.is_valid():
            if stale_version(request, attempt):
                form.add_error(None, 'Ответы изменились в другой вкладке. Скопируйте нужный текст и обновите страницу перед сдачей.')
            else:
                persist_answers(attempt, form)
                finish_attempt(attempt)
                return redirect('assessment_work', pk=pk)
    template = 'assessments/player.html' if room.assessment.presentation == 'journey' else 'assessments/work.html'
    return render(request, template, {'attempt': attempt, 'item': room.assessment, 'form': form,
        'rows': player_rows(room.assessment, form)}, status=409 if request.method == 'POST' and stale_version(request, attempt) else 200)


@require_POST
@never_cache
def save_answers(request, pk):
    attempt = student_attempt(request, pk)
    with transaction.atomic():
        Room.objects.select_for_update().get(pk=attempt.room_id)
        attempt = Attempt.objects.select_related('room__assessment').get(pk=pk)
        if attempt.submitted_at or attempt.expired:
            finish_attempt(attempt)
            return JsonResponse({'closed': True}, status=409)
        if stale_version(request, attempt):
            return JsonResponse({'conflict': True, 'version': attempt.version}, status=409)
        form = AnswersForm(request.POST, questions=attempt.room.assessment.questions.all())
        if not form.is_valid():
            return JsonResponse({'error': 'Проверьте ответы: текст до 10 000 символов, вариант из списка.'}, status=400)
        persist_answers(attempt, form)
    return JsonResponse({'saved': True, 'deadline': attempt.deadline.isoformat() if attempt.deadline else None, 'version': attempt.version})


def finalize_expired(room):
    for attempt in room.attempts.filter(submitted_at__isnull=True).select_related('room__assessment'):
        if attempt.expired:
            finish_attempt(attempt)


@login_required
@never_cache
def room(request, pk):
    with transaction.atomic():
        room = owned_room(request, pk, lock=True)
        finalize_expired(room)
    attempts = list(room.attempts.prefetch_related('answers'))
    prefetch_related_objects([room.assessment], 'questions')
    return render(request, 'assessments/room.html', {'room': room, 'attempts': attempts, 'summary':room_summary(room,attempts),
        'submitted_count': sum(a.submitted_at is not None for a in attempts),
        'join_url': request.build_absolute_uri(reverse('assessment_join')) + '?code=' + room.code})


@login_required
@require_GET
@never_cache
def room_state(request, pk):
    with transaction.atomic():
        current_room = owned_room(request,pk,lock=True)
        finalize_expired(current_room)
    attempts = list(current_room.attempts.prefetch_related('answers'))
    prefetch_related_objects([current_room.assessment], 'questions')
    return JsonResponse(room_summary(current_room,attempts))


@login_required
@require_POST
def close_room(request, pk):
    with transaction.atomic():
        room = owned_room(request, pk, lock=True)
        if room.is_open:
            room.is_open = False
            room.closed_at = timezone.now()
            room.save(update_fields=['is_open', 'closed_at'])
            finalize_expired(room)
    messages.info(request, 'Приём завершён. Все сохранённые ответы отправлены на проверку.')
    return redirect('assessment_room', pk=pk)


@login_required
@never_cache
def review(request, pk):
    attempt = get_object_or_404(Attempt, pk=pk, room__assessment__owner=request.user)
    with transaction.atomic():
        Room.objects.select_for_update().get(pk=attempt.room_id)
        attempt = Attempt.objects.select_related('room__assessment').get(pk=pk)
        if not attempt.submitted_at and attempt.expired:
            finish_attempt(attempt)
        if not attempt.submitted_at:
            messages.info(request, 'Ученик ещё выполняет работу.')
            return redirect('assessment_room', pk=attempt.room_id)
        answers = list(attempt.answers.select_related('question'))
        form = ReviewForm(request.POST if request.method == 'POST' else None, answers=answers)
        if request.method == 'POST' and form.is_valid():
            for answer in answers:
                answer.score = form.cleaned_data[f'score_{answer.pk}']
                answer.feedback = form.cleaned_data[f'feedback_{answer.pk}']
                answer.save(update_fields=['score', 'feedback'])
            messages.success(request, 'Проверка сохранена.')
            return redirect('assessment_room', pk=attempt.room_id)
        rows = [{'answer': a, 'score': form[f'score_{a.pk}'], 'feedback': form[f'feedback_{a.pk}']} for a in answers]
    return render(request, 'assessments/review.html', {'attempt': attempt, 'form': form, 'rows': rows})


def csv_safe(value):
    text = str(value)
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')) else text


@login_required
@never_cache
def export(request, pk):
    with transaction.atomic():
        room = owned_room(request, pk, lock=True)
        finalize_expired(room)
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="results-{room.pk}.csv"'
    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow(['Участник', 'Класс', 'Контрольная', 'Статус', 'Баллы', 'Максимум', 'Начало', 'Сдача'])
    for attempt in room.attempts.prefetch_related('answers'):
        state = 'Выполняет' if not attempt.submitted_at else ('На проверке' if attempt.needs_review else 'Проверено')
        writer.writerow([csv_safe(attempt.participant), csv_safe(room.group), csv_safe(room.assessment.title), state,
            attempt.score, room.assessment.max_score, timezone.localtime(attempt.started_at).strftime('%d.%m.%Y %H:%M'),
            timezone.localtime(attempt.submitted_at).strftime('%d.%m.%Y %H:%M') if attempt.submitted_at else ''])
    return response


@never_cache
@xframe_options_sameorigin
def attachment(request, pk):
    item = get_object_or_404(Assessment, pk=pk)
    teacher = request.user.is_authenticated and item.owner_id == request.user.pk
    attempt_ids = list(request.session.get('assessment_attempts', {}).values())
    student = Attempt.objects.filter(pk__in=attempt_ids, room__assessment=item, submitted_at__isnull=True,
        room__is_open=True).select_related('room__assessment') if attempt_ids else []
    library_access = request.user.is_authenticated and item.is_shared
    if not teacher and not library_access and not any(not a.expired for a in student):
        raise Http404
    if not item.file:
        raise Http404
    ext = Path(item.file.name).suffix.lower()
    content_type = {'.pdf': 'application/pdf', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
        '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}.get(ext, 'application/octet-stream')
    try:
        return FileResponse(item.file.open('rb'), content_type=content_type,
            as_attachment=request.GET.get('download') == '1' or ext in ('.docx', '.pptx'), filename=f'control-{item.pk}{ext}')
    except OSError:
        raise Http404('Файл временно недоступен')
