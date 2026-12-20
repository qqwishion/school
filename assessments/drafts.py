"""Private server-side drafts; guest ownership is bound to the Django session."""
import json
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required

from library.models import User
from .models import StudioDraft
from .validators import validate_scene

MAX_DRAFTS = 20


def draft_payload(data, include_imported=True):
    if not isinstance(data, dict):
        raise ValidationError('Не удалось прочитать черновик.')
    result = {}
    for name, maximum, default in [('title',150,''), ('subject',80,'Смешанная работа'),
            ('grade',40,'1–4 классы'), ('instructions',3000,'')]:
        value = data.get(name, default)
        if not isinstance(value, str) or len(value) > maximum:
            raise ValidationError('Проверьте название, предмет и инструкцию.')
        result[name] = value
    duration = data.get('duration',40)
    if (duration is not None and (type(duration) is not int or not 1 <= duration <= 240)) or type(data.get('untimed',True)) is not bool:
        raise ValidationError('Время должно быть от 1 до 240 минут.')
    result.update(duration=duration, untimed=data.get('untimed',True))
    folder = data.get('folder')
    if folder not in (None, '') and (type(folder) is not int or folder < 1):
        raise ValidationError('Выберите папку из списка.')
    result['folder'] = folder or None
    tasks = data.get('tasks',[])
    if not isinstance(tasks,list) or len(tasks) > 100:
        raise ValidationError('В черновике может быть до 100 заданий.')
    result['tasks'] = []
    ids = set()
    for index, task in enumerate(tasks):
        if not isinstance(task,dict):
            raise ValidationError(f'Проверьте задание {index + 1}.')
        clean = {}
        for name, maximum in [('id',100),('title',150),('prompt',10000),('correct_answer',500),
                ('hint',500),('subject',80),('topic',100)]:
            value = task.get(name,'')
            if not isinstance(value,str) or len(value) > maximum:
                raise ValidationError(f'Слишком длинный текст в задании {index + 1}.')
            clean[name] = value
        if not clean['id'] or clean['id'] in ids or task.get('kind') not in ('choice','short','order','text'):
            raise ValidationError('У заданий должны быть разные идентификаторы и известный тип ответа.')
        ids.add(clean['id'])
        options = task.get('options',[])
        if not isinstance(options,list) or len(options) > 10 or any(not isinstance(option,str) or len(option)>1000 for option in options):
            raise ValidationError('Добавьте не больше 10 коротких вариантов ответа.')
        points = task.get('points',1)
        grade = task.get('grade',1)
        if type(points) is not int or not 1 <= points <= 100 or type(grade) is not int or not 1 <= grade <= 11:
            raise ValidationError('Проверьте баллы и класс задания.')
        scene = task.get('scene') or {}
        if not isinstance(scene,dict):
            raise ValidationError('Проверьте наглядную сцену.')
        validate_scene(scene)
        clean.update(kind=task['kind'], options=options, points=points, grade=grade, scene=scene)
        result['tasks'].append(clean)
    result['imported'] = draft_payload({**data,'tasks':data.get('imported',[])},include_imported=False)['tasks'] if include_imported else []
    return result


def claim_guest_draft(request):
    guest_id = request.session.get('studio_guest_draft')
    if not request.user.is_authenticated or not guest_id:
        return
    try:
        guest_id = uuid.UUID(guest_id)
    except (ValueError,TypeError,AttributeError):
        request.session.pop('studio_guest_draft',None)
        return
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        draft = StudioDraft.objects.select_for_update().filter(pk=guest_id,owner__isnull=True).first()
        if draft:
            draft.owner = request.user
            draft.guest_session = None
            draft.save(update_fields=['owner','guest_session'])
            request.session['studio_current_draft'] = str(draft.pk)
    request.session.pop('studio_guest_draft',None)


def accessible_drafts(request):
    if request.user.is_authenticated:
        return StudioDraft.objects.filter(owner=request.user)
    if request.session.session_key:
        existing = StudioDraft.objects.filter(guest_session=request.session.session_key,owner__isnull=True)
        if existing.exists():
            return existing
    guest_id = request.session.get('studio_guest_draft')
    return StudioDraft.objects.filter(pk=guest_id,owner__isnull=True) if guest_id else StudioDraft.objects.none()


def get_draft(request, draft_id, lock=False):
    try:
        draft_id = uuid.UUID(str(draft_id))
    except (ValueError,TypeError,AttributeError) as error:
        raise Http404 from error
    queryset = accessible_drafts(request)
    if lock:
        queryset = queryset.select_for_update()
    try:
        return queryset.get(pk=draft_id)
    except StudioDraft.DoesNotExist as error:
        raise Http404 from error


def draft_data(draft):
    return {'id':str(draft.pk),'revision':draft.revision,'payload':draft.payload,'updated_at':draft.updated_at.isoformat()}


@never_cache
@require_POST
def save_draft(request):
    if len(request.body) > 512 * 1024:
        return JsonResponse({'error':'Черновик слишком большой: максимум 100 заданий.'},status=400)
    try:
        if not request.user.is_authenticated and not request.session.session_key:
            request.session.create()
        data = json.loads(request.body)
        if not isinstance(data,dict):
            raise ValidationError('Проверьте данные черновика.')
        payload = draft_payload(data.get('payload'))
        claim_guest_draft(request)
        if payload['folder'] and (not request.user.is_authenticated or not request.user.assessment_folders.filter(pk=payload['folder']).exists()):
            raise ValidationError('Эта папка недоступна.')
        with transaction.atomic():
            if data.get('id'):
                draft = get_draft(request,data['id'],lock=True)
                if type(data.get('revision')) is not int or data['revision'] != draft.revision:
                    return JsonResponse({'error':'Черновик изменён в другом окне. Откройте сохранённую версию, чтобы продолжить.','conflict':True},status=409)
                draft.payload = payload
                draft.revision += 1
                draft.save(update_fields=['payload','revision','updated_at'])
            else:
                if request.user.is_authenticated:
                    User.objects.select_for_update().get(pk=request.user.pk)
                creation_key = uuid.UUID(str(data['creation_key'])) if data.get('creation_key') else uuid.uuid4()
                previous = StudioDraft.objects.select_for_update().filter(pk=creation_key).first()
                if previous:
                    if not accessible_drafts(request).filter(pk=previous.pk).exists():
                        raise Http404
                    if previous.payload != payload:
                        return JsonResponse({'error':'Первая версия уже сохранена. Откройте её, чтобы продолжить.',
                            'conflict':True,'id':str(previous.pk)},status=409)
                    request.session['studio_current_draft'] = str(previous.pk)
                    if not request.user.is_authenticated:
                        request.session['studio_guest_draft'] = str(previous.pk)
                    return JsonResponse(draft_data(previous))
                if request.user.is_authenticated:
                    if request.user.studio_drafts.count() >= MAX_DRAFTS:
                        return JsonResponse({'error':'У вас уже 20 черновиков. Сохраните или удалите один из них в кабинете.'},status=409)
                else:
                    StudioDraft.objects.filter(owner__isnull=True,updated_at__lt=timezone.now()-timedelta(days=1)).delete()
                    existing = accessible_drafts(request).first()
                    if existing:
                        return JsonResponse({'error':'В этом браузере уже есть черновик. Обновите страницу, чтобы продолжить его.','conflict':True},status=409)
                    if StudioDraft.objects.filter(owner__isnull=True).count() >= 500:
                        return JsonResponse({'error':'Войдите в аккаунт, чтобы сохранить черновик.'},status=429)
                draft = StudioDraft.objects.create(id=creation_key,owner=request.user if request.user.is_authenticated else None,
                    guest_session=None if request.user.is_authenticated else request.session.session_key,payload=payload)
                if not request.user.is_authenticated:
                    request.session['studio_guest_draft'] = str(draft.pk)
            request.session['studio_current_draft'] = str(draft.pk)
        return JsonResponse(draft_data(draft))
    except IntegrityError:
        return JsonResponse({'error':'Черновик уже создан в другом окне. Откройте сохранённую версию.','conflict':True},status=409)
    except (ValueError,UnicodeError,ValidationError) as error:
        return JsonResponse({'error':' '.join(error.messages) if isinstance(error,ValidationError) else 'Не удалось прочитать черновик.'},status=400)


@login_required
@require_POST
@never_cache
def delete_draft(request, pk):
    draft = get_draft(request,pk)
    if request.POST.get('confirm') != '1':
        return render(request,'assessments/delete_draft.html',{'draft':draft})
    draft.delete()
    if request.session.get('studio_current_draft') == str(pk):
        request.session.pop('studio_current_draft',None)
    return redirect('assessments')
