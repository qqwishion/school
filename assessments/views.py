import csv
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from .forms import AssessmentForm, AnswersForm, JoinForm, QuestionFormSet, ReviewForm, RoomForm
from .models import Answer, Assessment, Attempt, Question, Room
from .services import finish_attempt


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


@login_required
@never_cache
def dashboard(request):
    items = Assessment.objects.filter(owner=request.user).annotate(question_count=Count('questions', distinct=True))
    return render(request, 'assessments/dashboard.html', {'items': items})


@login_required
@never_cache
def edit(request, pk=None):
    with transaction.atomic():
        item = owned(request, pk, lock=True) if pk else Assessment(owner=request.user)
        if pk and item.rooms.exists():
            messages.info(request, 'Работа уже проводилась. Вопросы и ключи сохранены для достоверности результатов.')
            return redirect('assessment_detail', pk=item.pk)
        form = AssessmentForm(request.POST if request.method == 'POST' else None, request.FILES or None, instance=item)
        questions = QuestionFormSet(request.POST if request.method == 'POST' else None, instance=item, prefix='questions')
        if request.method == 'POST':
            valid_form, valid_questions = form.is_valid(), questions.is_valid()
            if valid_form and valid_questions:
                item = form.save()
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
                messages.success(request, 'Контрольная сохранена. Теперь её можно запустить для класса.')
                return redirect('assessment_detail', pk=item.pk)
    return render(request, 'assessments/edit.html', {'form': form, 'questions': questions, 'item': item})


@login_required
@never_cache
def overview(request, pk):
    item = owned(request, pk)
    return render(request, 'assessments/detail.html', {'item': item, 'room_form': RoomForm(), 'rooms': item.rooms.all()})


@login_required
@require_POST
def copy_assessment(request, pk):
    with transaction.atomic():
        original = owned(request, pk, lock=True)
        copy = Assessment.objects.create(owner=request.user, title=(original.title[:140] + ' · копия'),
            subject=original.subject, grade=original.grade, duration=original.duration,
            instructions=original.instructions, file=original.file.name)
        Question.objects.bulk_create([Question(assessment=copy, order=q.order, prompt=q.prompt,
            kind=q.kind, options=q.options, correct_answer=q.correct_answer, points=q.points)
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
    for answer in attempt.answers.all():
        answer.text = form.cleaned_data[f'q_{answer.question_id}']
        answer.save(update_fields=['text'])


@never_cache
def work(request, pk):
    attempt = student_attempt(request, pk)
    with transaction.atomic():
        room = Room.objects.select_for_update().get(pk=attempt.room_id)
        attempt = Attempt.objects.select_related('room__assessment').get(pk=pk)
        if not attempt.submitted_at and attempt.expired:
            finish_attempt(attempt)
        if attempt.submitted_at:
            return render(request, 'assessments/submitted.html', {'attempt': attempt})
        initial = {f'q_{a.question_id}': a.text for a in attempt.answers.all()}
        form = AnswersForm(request.POST if request.method == 'POST' else None,
            questions=room.assessment.questions.all(), initial=initial)
        if request.method == 'POST' and form.is_valid():
            persist_answers(attempt, form)
            finish_attempt(attempt)
            return redirect('assessment_work', pk=pk)
    return render(request, 'assessments/work.html', {'attempt': attempt, 'item': room.assessment, 'form': form})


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
        form = AnswersForm(request.POST, questions=attempt.room.assessment.questions.all())
        if not form.is_valid():
            return JsonResponse({'error': 'Проверьте ответы: текст до 10 000 символов, вариант из списка.'}, status=400)
        persist_answers(attempt, form)
    return JsonResponse({'saved': True, 'deadline': attempt.deadline.isoformat()})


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
    return render(request, 'assessments/room.html', {'room': room, 'attempts': attempts,
        'submitted_count': sum(a.submitted_at is not None for a in attempts),
        'join_url': request.build_absolute_uri(reverse('assessment_join')) + '?code=' + room.code})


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
    if not teacher and not any(not a.expired for a in student):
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
