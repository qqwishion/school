from django.conf import settings
from assessments.task_bank import TASKS

def site_context(request):
    return {'demo_mode': settings.DEMO_MODE, 'task_bank_count': len(TASKS)}
