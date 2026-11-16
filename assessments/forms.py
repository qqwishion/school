from pathlib import Path
from zipfile import BadZipFile, ZipFile

from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.core.files.uploadedfile import UploadedFile

from library.validators import inspect_file
from .models import Assessment, Question, Room


def validate_assessment_file(file):
    if Path(file.name).suffix.lower() != '.docx':
        inspect_file(file)
        return
    if not 0 < file.size <= 20 * 1024 * 1024:
        raise ValidationError('Файл должен быть непустым и не больше 20 МБ.')
    try:
        with ZipFile(file) as archive:
            names = archive.namelist()
            if '[Content_Types].xml' not in names or 'word/document.xml' not in names or any('vbaproject' in n.lower() for n in names):
                raise ValidationError('Некорректный DOCX или документ содержит макросы.')
    except (BadZipFile, OSError, ValueError) as exc:
        raise ValidationError('Файл DOCX повреждён.') from exc
    finally:
        file.seek(0)


class PrivateFileInput(forms.ClearableFileInput):
    template_name = 'assessments/file_widget.html'


class AssessmentForm(forms.ModelForm):
    class Meta:
        model = Assessment
        fields = ['title', 'subject', 'grade', 'duration', 'instructions', 'file']
        widgets = {'instructions': forms.Textarea(attrs={'rows': 3}),
                   'file': PrivateFileInput(attrs={'accept': '.pdf,.docx,.pptx,.png,.jpg,.jpeg'})}
        help_texts = {'file': 'PDF, DOCX, PPTX или изображение, до 20 МБ. PDF можно читать прямо на странице работы.',
                      'instructions': 'Объясните порядок выполнения и разрешённые материалы.'}

    def clean_file(self):
        file = self.cleaned_data.get('file')
        if isinstance(file, UploadedFile):
            validate_assessment_file(file)
        return file


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ['prompt', 'kind', 'options', 'correct_answer', 'points']
        widgets = {'prompt': forms.Textarea(attrs={'rows': 2}), 'options': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'correct_answer': 'Для выбора ответа укажите полный текст одного варианта. Для короткого ответа регистр и лишние пробелы не учитываются.'}

    def clean(self):
        data = super().clean()
        kind = data.get('kind')
        correct = data.get('correct_answer', '').strip()
        options = [s.strip() for s in data.get('options', '').splitlines() if s.strip()]
        if kind in ('short', 'choice') and not correct:
            self.add_error('correct_answer', 'Укажите ответ для автоматической проверки.')
        if kind == 'choice':
            if len(options) < 2 or len(options) > 10 or len(set(options)) != len(options):
                self.add_error('options', 'Нужно от 2 до 10 разных вариантов.')
            if correct and correct not in options:
                self.add_error('correct_answer', 'Ответ должен совпадать с одним из вариантов.')
        return data


class QuestionSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        active = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get('DELETE')]
        if not active:
            raise ValidationError('Добавьте хотя бы один вопрос или поле для ответа на задание из файла.')


QuestionFormSet = inlineformset_factory(Assessment, Question, form=QuestionForm, formset=QuestionSet,
    extra=0, can_delete=True, min_num=1, max_num=100, validate_max=True)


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


class AnswersForm(forms.Form):
    def __init__(self, *args, questions, **kwargs):
        super().__init__(*args, **kwargs)
        for question in questions:
            if question.kind == 'choice':
                field = forms.ChoiceField(choices=[('', 'Выберите ответ')] + [(s, s) for s in question.choices])
            else:
                field = forms.CharField(max_length=10000, widget=forms.Textarea(attrs={'rows': 4})
                    if question.kind == 'text' else forms.TextInput())
            field.required = False
            field.label = question.prompt
            field.help_text = f'Максимум баллов: {question.points}'
            self.fields[f'q_{question.pk}'] = field


class ReviewForm(forms.Form):
    def __init__(self, *args, answers, **kwargs):
        super().__init__(*args, **kwargs)
        for answer in answers:
            self.fields[f'score_{answer.pk}'] = forms.IntegerField(label='Баллы', min_value=0,
                max_value=answer.question.points, initial=answer.score, required=True)
            self.fields[f'feedback_{answer.pk}'] = forms.CharField(label='Комментарий', required=False,
                max_length=3000, initial=answer.feedback, widget=forms.Textarea(attrs={'rows': 2}))
