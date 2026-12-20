from django.utils import timezone


def normalize(text):
    return ' '.join(text.split()).casefold()


def answer_matches(kind, text, key):
    if kind == 'order':
        # Preserve element boundaries: ["a b", "a", "b"] is not ["a", "b", "a b"].
        return [normalize(line) for line in text.splitlines() if line.strip()] == [normalize(line) for line in key.splitlines() if line.strip()]
    if kind == 'choice':
        return text.strip() == key.strip()
    return normalize(text) == normalize(key)


def finish_attempt(attempt):
    """Caller holds the room lock. Grading always uses server-side answer keys."""
    if attempt.submitted_at:
        return
    for answer in attempt.answers.select_related('question'):
        question = answer.question
        if question.kind != 'text':
            answer.score = question.points if answer_matches(question.kind, answer.text, question.correct_answer) else 0
            answer.save(update_fields=['score'])
    attempt.submitted_at = min(timezone.now(), attempt.deadline) if attempt.deadline else timezone.now()
    attempt.save(update_fields=['submitted_at'])
