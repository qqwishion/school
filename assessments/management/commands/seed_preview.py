from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from assessments.models import Assessment, Question
from assessments.task_bank import BANK, question_data
from library.models import User


class Command(BaseCommand):
    help = 'Create three clearly marked sample routes in the isolated public preview only.'

    @transaction.atomic
    def handle(self, *args, **options):
        if settings.SETTINGS_MODULE != 'shag.preview_settings':
            raise CommandError('seed_preview is only available in the isolated preview settings.')
        owner, created = User.objects.get_or_create(email='demo-library@example.invalid', defaults={'first_name': 'Примеры Орбиты'})
        if created:
            owner.set_unusable_password()
            owner.save(update_fields=['password'])
        samples = [
            ('Демо · Звёздная экспедиция', 'Математика', '1–2 классы', ['m-count-2', 'm-add-1', 'm-sub-3', 'm-compare-2', 'm-series-1']),
            ('Демо · Читаем и собираем', 'Русский язык', '1–2 классы', ['r-alpha-5', 'r-syllable-2', 'r-read-1', 'r-sentence-1']),
            ('Демо · Маленькие открытия', 'Смешанная работа', '1–3 классы', ['w-1-3', 'w-2-2', 'l-order-2', 'm-add-3', 'r-opposite-1']),
        ]
        count = 0
        for title, subject, grade, ids in samples:
            item, created = Assessment.objects.get_or_create(owner=owner, title=title, defaults={
                'subject': subject, 'grade': grade, 'duration': 40, 'untimed': True,
                'presentation': 'journey', 'is_shared': True, 'shared_at': timezone.now(),
                'instructions': 'Демонстрационный маршрут. Добавьте копию в свои работы, проверьте задания и измените их для своего класса.'})
            if created:
                Question.objects.bulk_create([Question(assessment=item, order=index, **question_data(BANK[key])) for index, key in enumerate(ids)])
                count += 1
        self.stdout.write(f'Prepared {count} sample routes for the isolated preview.')
