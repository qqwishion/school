from io import BytesIO
from math import cos, sin, pi
from xml.sax.saxutils import escape

from django.contrib.auth.decorators import login_required
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from reportlab.graphics.shapes import Drawing, Circle, Rect, Polygon, Line, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

from library.pdf import cyrillic_font
from .forms import order_options
from .models import Assessment

INK = colors.HexColor('#203b38')
MUTED = colors.HexColor('#64736c')
LINE = colors.HexColor('#cddace')


def scene_drawing(scene, width):
    if not scene or scene.get('kind') not in ('count','addition','takeaway','compare'):
        return None
    left, right = scene.get('left',0), scene.get('right',0)
    if type(left) is not int or type(right) is not int or not 1 <= left <= 12 or not 0 <= right <= 12:
        return None
    groups = [left,right] if scene['kind'] in ('addition','compare') else [left]
    drawing = Drawing(width,62)
    gap = min(24,(width-24-(32 if len(groups)>1 else 0))/max(sum(groups),1))
    total_width = sum(groups) * gap + (32 if len(groups)>1 else 0)
    x = max(12,(width-total_width)/2)
    for group_index,count in enumerate(groups):
        if group_index:
            # Operators are vector strokes and do not rely on a symbol font.
            if scene['kind']=='addition':
                drawing.add(Line(x+5,28,x+19,28,strokeColor=INK,strokeWidth=1.5))
                drawing.add(Line(x+12,21,x+12,35,strokeColor=INK,strokeWidth=1.5))
            else:
                drawing.add(String(x+7,22,'?',fontName='Shag',fontSize=17,fillColor=INK))
            x += 32
        for index in range(count):
            cx,cy,r = x+gap/2,28,min(8,gap*.34)
            removed = scene['kind']=='takeaway' and index >= left-right
            fill = colors.HexColor('#e5eae3') if removed else colors.HexColor('#e8c767')
            if scene.get('symbol')=='block':
                drawing.add(Rect(cx-r,cy-r,2*r,2*r,fillColor=fill if removed else colors.HexColor('#aed1bd'),strokeColor=MUTED,strokeWidth=.7))
            elif scene.get('symbol')=='apple':
                drawing.add(Circle(cx,cy,r,fillColor=fill if removed else colors.HexColor('#efb393'),strokeColor=MUTED,strokeWidth=.7))
                drawing.add(Line(cx,cy+r,cx+2,cy+r+5,strokeColor=MUTED,strokeWidth=1.2))
            else:
                points = []
                for vertex in range(10):
                    angle = pi/2 + vertex*pi/5
                    radius = r if vertex%2==0 else r*.43
                    points.extend([cx+radius*cos(angle),cy+radius*sin(angle)])
                drawing.add(Polygon(points,fillColor=fill,strokeColor=MUTED,strokeWidth=.5))
            if removed:
                drawing.add(Line(cx-r-2,cy-r-2,cx+r+2,cy+r+2,strokeColor=MUTED,strokeWidth=1))
            x += gap
    return drawing


def make_assessment_pdf(item, answers=False):
    font = cyrillic_font()
    body = ParagraphStyle('Body',fontName=font,fontSize=12,leading=19,textColor=INK,spaceAfter=9)
    title = ParagraphStyle('Title',parent=body,fontSize=23,leading=31,spaceAfter=15)
    small = ParagraphStyle('Small',parent=body,fontSize=9,leading=14,textColor=MUTED,spaceAfter=10)
    label = ParagraphStyle('Label',parent=small,textColor=INK,keepWithNext=True,spaceBefore=17)
    answer_style = ParagraphStyle('Answer',parent=body,textColor=colors.HexColor('#244e43'),backColor=colors.HexColor('#edf2eb'),borderPadding=8,spaceBefore=7,spaceAfter=15)
    output = BytesIO()
    document = SimpleDocTemplate(output,pagesize=A4,leftMargin=44,rightMargin=44,topMargin=40,bottomMargin=44,
        title=item.title+(' · Ответы для учителя' if answers else ' · Рабочий лист'),author='Орбита')
    story = []
    def add(text, style=body):
        story.append(Paragraph(escape(str(text)).replace('\n','<br/>'),style))
    add('ОРБИТА / '+('ОТВЕТЫ ДЛЯ УЧИТЕЛЯ' if answers else 'РАБОЧИЙ ЛИСТ'),small)
    add(item.title,title)
    add(f'{item.subject} · {item.grade}',small)
    if not answers:
        add('Имя: ____________________________    Дата: ______________',small)
    if item.instructions:
        add(item.instructions)
    if item.file:
        add('У работы есть отдельный файл с заданиями. Его нужно получить у учителя.',small)
    for index,question in enumerate(item.questions.all(),1):
        add(f'{index:02d} / {question.points} балл(а)',label)
        add(question.prompt)
        scene = scene_drawing(question.scene,document.width)
        if scene:
            story.append(scene)
        if question.kind in ('choice','order'):
            options = order_options(question) if question.kind=='order' else question.choices
            for number,option in enumerate(options,1):
                add(f'{number}.  {option}')
            if question.kind=='order':
                add('Расставь номера в правильном порядке: ___________________',small)
        elif not answers:
            for _ in range(4 if question.kind=='text' else 2):
                story.append(Spacer(1,15))
                story.append(HRFlowable(width='100%',color=LINE,thickness=.6))
        if answers:
            add('Ответ: '+(question.correct_answer if question.kind!='text' else 'Свободный ответ. Проверяет учитель.'),answer_style)
            if question.hint:
                add('Подсказка: '+question.hint,small)
        story.append(Spacer(1,7))
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(font,8)
        canvas.setFillColor(MUTED)
        canvas.drawString(44,23,'Орбита · '+('Ответы для учителя' if answers else 'Рабочий лист'))
        canvas.drawRightString(A4[0]-44,23,str(doc.page))
        canvas.restoreState()
    document.build(story,onFirstPage=footer,onLaterPages=footer)
    return output.getvalue()


@login_required
@require_GET
@never_cache
def worksheet(request, pk):
    item = get_object_or_404(Assessment.objects.prefetch_related('questions'),pk=pk,owner=request.user)
    answers = request.GET.get('answers')=='1'
    return FileResponse(BytesIO(make_assessment_pdf(item,answers)),as_attachment=True,
        filename=f'orbita-{item.pk}-'+('answers' if answers else 'worksheet')+'.pdf',content_type='application/pdf')
