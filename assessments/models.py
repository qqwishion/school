import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from library.models import private_path
from .validators import validate_scene


def room_code():
    return ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(8))


class AssessmentFolder(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assessment_folders')
    name = models.CharField('Название папки', max_length=60)
    name_key = models.CharField(max_length=120, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name_key', 'pk']
        constraints = [models.UniqueConstraint(fields=['owner', 'name_key'], name='unique_owner_folder_name')]

    def save(self, *args, **kwargs):
        self.name = ' '.join(self.name.split())
        self.name_key = self.name.casefold()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class StudioDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name='studio_drafts')
    guest_session = models.CharField(max_length=40,null=True,blank=True,unique=True,editable=False)
    payload = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ['-updated_at']


class Assessment(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    folder = models.ForeignKey(AssessmentFolder, on_delete=models.SET_NULL, null=True, blank=True, related_name='works', verbose_name='Папка')
    title = models.CharField('Название контрольной', max_length=150)
    subject = models.CharField('Предмет', max_length=80)
    grade = models.CharField('Класс / уровень', max_length=40)
    instructions = models.TextField('Инструкция ученику', blank=True)
    duration = models.PositiveSmallIntegerField('Время на выполнение, минут', default=40,
        validators=[MinValueValidator(1), MaxValueValidator(240)])
    file = models.FileField('Файл с заданиями', upload_to=private_path, blank=True)
    is_shared = models.BooleanField('Опубликовать в общей медиатеке', default=False)
    shared_at = models.DateTimeField(null=True, blank=True)
    presentation = models.CharField('Как показывать задания', max_length=12, default='classic',
        choices=[('classic', 'Все задания на странице'), ('journey', 'Маршрут · по одному заданию')])
    untimed = models.BooleanField('Без ограничения времени', default=False)
    creation_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if self.folder_id and self.owner_id and self.folder.owner_id != self.owner_id:
            from django.core.exceptions import ValidationError
            raise ValidationError({'folder': 'Выберите папку из своего кабинета.'})

    @property
    def max_score(self):
        return sum(q.points for q in self.questions.all())


class Question(models.Model):
    KINDS = [('short', 'Короткий ответ · автопроверка'), ('choice', 'Выбор ответа · автопроверка'),
             ('text', 'Развёрнутый ответ · проверка учителем'), ('order', 'Расставить по порядку · автопроверка')]
    assessment = models.ForeignKey(Assessment, related_name='questions', on_delete=models.CASCADE)
    order = models.PositiveSmallIntegerField(default=0)
    prompt = models.TextField('Вопрос / номер задания из файла')
    kind = models.CharField('Тип ответа', max_length=10, choices=KINDS, default='text')
    options = models.TextField('Варианты ответа — каждый с новой строки', blank=True)
    correct_answer = models.CharField('Правильный ответ', max_length=500, blank=True)
    points = models.PositiveSmallIntegerField('Баллы', default=1,
        validators=[MinValueValidator(1), MaxValueValidator(100)])
    scene = models.JSONField('Наглядная сцена', default=dict, blank=True, validators=[validate_scene])
    hint = models.CharField('Подсказка по кнопке', max_length=500, blank=True)

    class Meta:
        ordering = ['order', 'pk']

    @property
    def choices(self):
        return [s.strip() for s in self.options.splitlines() if s.strip()]


class Room(models.Model):
    assessment = models.ForeignKey(Assessment, related_name='rooms', on_delete=models.CASCADE)
    code = models.CharField(max_length=8, unique=True, default=room_code, editable=False)
    group = models.CharField('Класс / группа', max_length=80)
    is_open = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class Attempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(Room, related_name='attempts', on_delete=models.CASCADE)
    participant = models.CharField('Имя или псевдоним', max_length=80)
    started_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['started_at']

    @property
    def deadline(self):
        deadline = None if self.room.assessment.untimed else self.started_at + timedelta(minutes=self.room.assessment.duration)
        if self.room.closed_at:
            deadline = min(deadline, self.room.closed_at) if deadline else self.room.closed_at
        return deadline

    @property
    def expired(self):
        return not self.room.is_open or (self.deadline is not None and timezone.now() >= self.deadline)

    @property
    def score(self):
        return sum(a.score or 0 for a in self.answers.all())

    @property
    def needs_review(self):
        return any(a.score is None for a in self.answers.all())


class Answer(models.Model):
    attempt = models.ForeignKey(Attempt, related_name='answers', on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    text = models.TextField(blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    feedback = models.TextField(blank=True)

    class Meta:
        ordering = ['question__order', 'pk']
        constraints = [models.UniqueConstraint(fields=['attempt', 'question'], name='unique_attempt_question')]
