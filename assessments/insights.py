from django.urls import reverse


def room_summary(room, attempts):
    questions = list(room.assessment.questions.all())
    points = {question.pk:question.points for question in questions}
    max_score = sum(points.values())
    checked = []
    pending = 0
    rows = []
    by_question = {question.pk:{'number':index,'title':question.prompt[:120],'graded':0,'full':0}
        for index,question in enumerate(questions,1)}
    for attempt in attempts:
        answers = list(attempt.answers.all())
        submitted = attempt.submitted_at is not None
        needs_review = submitted and any(answer.score is None for answer in answers)
        score = sum(answer.score or 0 for answer in answers)
        if needs_review:
            pending += 1
        elif submitted:
            checked.append(score)
        if submitted:
            for answer in answers:
                if answer.score is not None and answer.question_id in by_question:
                    stats = by_question[answer.question_id]
                    stats['graded'] += 1
                    stats['full'] += answer.score == points[answer.question_id]
        rows.append({'id':str(attempt.pk),'participant':attempt.participant,'submitted':submitted,'needs_review':needs_review,
            'status':'Нужна проверка' if needs_review else 'Проверено' if submitted else 'Выполняет',
            'answered':sum(bool(answer.text.strip()) for answer in answers),'total':len(questions),
            'score':score if submitted else None,'max_score':max_score,
            'review_url':reverse('assessment_review',args=[attempt.pk]) if submitted else None,
            'deadline':attempt.deadline.isoformat() if attempt.deadline else None})
    submitted_count = sum(row['submitted'] for row in rows)
    return {'is_open':room.is_open,'total':len(rows),'active':len(rows)-submitted_count,
        'submitted':submitted_count,'pending':pending,'checked':len(checked),'max_score':max_score,
        'mean_percent':round(sum(checked)*100/(len(checked)*max_score)) if checked and max_score else None,
        'attempts':rows,'questions':list(by_question.values())}
