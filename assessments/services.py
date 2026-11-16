from django.utils import timezone


def normalize(text):
    return ' '.join(text.split()).casefold()


def finish_attempt(attempt):
    """Caller holds the room lock. Grading always uses server-side answer keys."""
    if attempt.submitted_at:
        return
    for answer in attempt.answers.select_related('question'):
        question = answer.question
        if question.kind != 'text':
            answer.score = question.points if normalize(answer.text) == normalize(question.correct_answer) else 0
            answer.save(update_fields=['score'])
    attempt.submitted_at = min(timezone.now(), attempt.deadline)
    attempt.save(update_fields=['submitted_at'])
