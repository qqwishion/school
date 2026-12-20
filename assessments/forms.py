from pathlib import Path
import json
import random

from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.core.files.uploadedfile import UploadedFile

from library.validators import inspect_file
from .models import Assessment, Question, Room, AssessmentFolder
from .documents import inspect_docx
from .validators import validate_scene


def validate_assessment_file(file):
    if Path(file.name).suffix.lower() != '.docx':
        inspect_file(file)
        return
    inspect_docx(file)


class PrivateFileInput(forms.ClearableFileInput):
    template_name = 'assessments/file_widget.html'


class MediaFilterForm(forms.Form):
    q = forms.CharField(label='Поиск по медиатеке', required=False, max_length=150,
        widget=forms.TextInput(attrs={'type': 'search', 'placeholder': 'Название, предмет или класс'}))
    subject = forms.ChoiceField(label='Предмет', required=False)
    grade = forms.ChoiceField(label='Класс / уровень', required=False)
    format = forms.ChoiceField(label='Содержание', required=False,
        choices=[('', 'Все работы'), ('file', 'С готовым файлом'), ('online', 'С вопросами онлайн')])
    sort = forms.ChoiceField(label='Порядок', required=False,
        choices=[('', 'Сначала новые'), ('title', 'По названию')])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        shared = Assessment.objects.filter(is_shared=True)
        for field, label in [('subject', 'Все предметы'), ('grade', 'Все классы')]:
            values = shared.order_by(field).values_list(field, flat=True).distinct()
            self.fields[field].choices = [('', label)] + [(value, value) for value in values]


class AssessmentForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Existing open forms may be submitted after an application upgrade.
        self.fields['presentation'].required = False
        owner_id = self.instance.owner_id
        self.fields['folder'].queryset = AssessmentFolder.objects.filter(owner_id=owner_id) if owner_id else AssessmentFolder.objects.none()

    def clean_presentation(self):
        return self.cleaned_data.get('presentation') or self.instance.presentation or 'classic'

    def clean_folder(self):
        return self.cleaned_data.get('folder') if 'folder' in self.data else self.instance.folder

    class Meta:
        model = Assessment
        fields = ['title', 'folder', 'subject', 'grade', 'duration', 'untimed', 'presentation', 'instructions', 'file', 'is_shared']
        widgets = {'instructions': forms.Textarea(attrs={'rows': 3}),
                   'file': PrivateFileInput(attrs={'accept': '.pdf,.docx,.pptx,.png,.jpg,.jpeg'})}
        help_texts = {'file': 'PDF, DOCX, PPTX или изображение, до 20 МБ. Файл сохранится на сайте и будет доступен с других устройств.',
                      'is_shared': 'Другие учителя смогут просматривать файл и копировать задания с ключами в свой кабинет. Публикуйте свои материалы без персональных данных учеников.',
                      'instructions': 'Объясните порядок выполнения и разрешённые материалы.',
                      'untimed': 'Работа останется открытой, пока ученик не сдаст её или вы не завершите проведение.',
                      'presentation': 'Маршрут показывает одно задание за раз. Ученик может вернуться к предыдущему.'}

    def clean_file(self):
        file = self.cleaned_data.get('file')
        if isinstance(file, UploadedFile):
            validate_assessment_file(file)
        return file


class QuestionForm(forms.ModelForm):
    visual_kind = forms.ChoiceField(label='Наглядный показ', required=False, choices=[('', 'Без сцены'),
        ('count', 'Счёт предметов'), ('addition', 'Собрать две группы'), ('takeaway', 'Убрать часть предметов'), ('compare', 'Сравнить группы')])
    visual_left = forms.IntegerField(label='Предметов в первой группе', min_value=1, max_value=12, required=False)
    visual_right = forms.IntegerField(label='Предметов во второй группе / убрать', min_value=0, max_value=12, required=False)
    visual_symbol = forms.ChoiceField(label='Предметы', required=False, choices=[('', 'По умолчанию: звёзды'), ('star', 'Звёзды'), ('block', 'Фишки'), ('apple', 'Яблоки')])

    class Meta:
        model = Question
        fields = ['prompt', 'kind', 'options', 'correct_answer', 'points', 'hint']
        widgets = {'prompt': forms.Textarea(attrs={'rows': 2}), 'options': forms.Textarea(attrs={'rows': 3}),
            'correct_answer': forms.Textarea(attrs={'rows': 2})}
        help_texts = {'correct_answer': 'Для выбора — полный текст варианта. Для порядка — элементы в правильном порядке, каждый с новой строки. Короткий ответ проверяется без учёта регистра и лишних пробелов.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        scene = self.instance.scene or {}
        for field, key in [('visual_kind', 'kind'), ('visual_left', 'left'), ('visual_right', 'right'), ('visual_symbol', 'symbol')]:
            if key in scene:
                self.initial[field] = scene[key]

    def clean(self):
        data = super().clean()
        kind = data.get('kind')
        correct = data.get('correct_answer', '').strip()
        options = [s.strip() for s in data.get('options', '').splitlines() if s.strip()]
        if kind in ('short', 'choice', 'order') and not correct:
            self.add_error('correct_answer', 'Укажите ответ для автоматической проверки.')
        if kind == 'choice':
            if len(options) < 2 or len(options) > 10 or len(set(options)) != len(options):
                self.add_error('options', 'Нужно от 2 до 10 разных вариантов.')
            if correct and correct not in options:
                self.add_error('correct_answer', 'Ответ должен совпадать с одним из вариантов.')
        if kind == 'order':
            ordered = [s.strip() for s in correct.splitlines() if s.strip()]
            if not 2 <= len(options) <= 10 or len(set(options)) != len(options):
                self.add_error('options', 'Для порядка нужны от 2 до 10 разных элементов.')
            if len(ordered) != len(options) or set(ordered) != set(options):
                self.add_error('correct_answer', 'В ключе должны быть все элементы ровно по одному разу, каждый с новой строки.')
        scene = {}
        if data.get('visual_kind'):
            scene = {'kind': data['visual_kind'], 'left': data.get('visual_left'),
                'right': 0 if data['visual_kind'] == 'count' else data.get('visual_right'),
                'symbol': data.get('visual_symbol') or 'star'}
            try:
                validate_scene(scene)
            except ValidationError as exc:
                self.add_error('visual_kind', exc)
        self.instance.scene = scene
        return data


class QuestionSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        active = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get('DELETE')]
        if not active and not self.instance.file:
            raise ValidationError('Добавьте хотя бы один вопрос или загрузите файл с заданиями.')


QuestionFormSet = inlineformset_factory(Assessment, Question, form=QuestionForm, formset=QuestionSet,
    extra=1, can_delete=True, min_num=0, max_num=100, validate_max=True)


class RoomForm(forms.ModelForm):
    class Meta:
        model = Room
        fields = ['group']
        widgets = {'group': forms.TextInput(attrs={'placeholder': 'Например, 7 «А»'})}


class JoinForm(forms.Form):
    code = forms.CharField(label='Код контрольной', max_length=8, min_length=8,
        widget=forms.TextInput(attrs={'autocomplete': 'off', 'autocapitalize': 'characters'}))
    participant = forms.CharField(label='Имя или псевдоним', max_length=80,
        help_text='Укажите имя или обозначение, которое сообщил учитель. Аккаунт не нужен.')

    def clean_code(self):
        return self.cleaned_data['code'].strip().upper()


def order_options(question):
    options = question.choices.copy()
    random.Random(str(question.pk)).shuffle(options)
    if '\n'.join(options) == question.correct_answer.strip():
        options = options[1:] + options[:1]
    return options


class AnswersForm(forms.Form):
    def __init__(self, *args, questions, journey=False, **kwargs):
        super().__init__(*args, **kwargs)
        questions = list(questions)
        for question in questions:
            if question.kind == 'choice':
                field = forms.ChoiceField(choices=([(s, s) for s in question.choices] if journey else
                    [('', 'Выберите ответ')] + [(s, s) for s in question.choices]),
                    widget=forms.RadioSelect if journey else forms.Select)
            elif question.kind == 'order':
                options = order_options(question)
                field = forms.CharField(max_length=10000, widget=forms.Textarea(attrs={
                    'rows': len(options), 'data-order-options': json.dumps(options, ensure_ascii=False)}))
            else:
                field = forms.CharField(max_length=10000, widget=forms.Textarea(attrs={'rows': 4})
                    if question.kind == 'text' else forms.TextInput())
            field.required = False
            if question.kind != 'choice':
                field.widget.attrs['aria-label'] = question.prompt
            field.label = question.prompt
            field.help_text = f'Максимум баллов: {question.points}'
            self.fields[f'q_{question.pk}'] = field
        self.questions = {f'q_{question.pk}': question for question in questions}

    def clean(self):
        data = super().clean()
        for name, question in self.questions.items():
            if question.kind == 'order' and data.get(name):
                ordered = [line.strip() for line in data[name].splitlines() if line.strip()]
                if len(ordered) != len(question.choices) or set(ordered) != set(question.choices):
                    self.add_error(name, 'Используйте каждый предложенный элемент ровно один раз.')
                else:
                    data[name] = '\n'.join(ordered)
        return data


class ReviewForm(forms.Form):
    def __init__(self, *args, answers, **kwargs):
        super().__init__(*args, **kwargs)
        for answer in answers:
            self.fields[f'score_{answer.pk}'] = forms.IntegerField(label='Баллы', min_value=0,
                max_value=answer.question.points, initial=answer.score, required=True)
            self.fields[f'feedback_{answer.pk}'] = forms.CharField(label='Комментарий', required=False,
                max_length=3000, initial=answer.feedback, widget=forms.Textarea(attrs={'rows': 2}))
