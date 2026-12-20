from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from assessments.models import StudioDraft


class Command(BaseCommand):
    help = 'Remove guest drafts unused for a day. Account-owned drafts are retained.'

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=1)
        count, _ = StudioDraft.objects.filter(owner__isnull=True, updated_at__lt=cutoff).delete()
        self.stdout.write(f'Expired guest drafts removed: {count}')
