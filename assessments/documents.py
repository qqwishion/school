"""Bounded DOCX reader. Reads XML in memory, never extracts or fetches resources."""
import re
from io import BytesIO
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from django.core.exceptions import ValidationError

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def safe_xml(raw):
    if len(raw) > 2 * 1024 * 1024:
        raise ValidationError('Текстовая часть Word слишком велика для разбора.')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError as exc:
        raise ValidationError('Для импорта сохраните документ Word в стандартном DOCX с текстом UTF-8.') from exc
    if '\x00' in text or re.search(r'<!\s*(?:DOCTYPE|ENTITY)', text, re.I):
        raise ValidationError('Документ содержит неподдерживаемые объявления XML.')
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValidationError('Текстовая часть DOCX повреждена.') from exc


def validate_archive(archive):
    infos = archive.infolist()
    names = [entry.filename for entry in infos]
    if len(infos) > 500 or len(set(names)) != len(names):
        raise ValidationError('Слишком много частей документа или есть повторяющиеся части.')
    if not {'[Content_Types].xml', 'word/document.xml'}.issubset(names):
        raise ValidationError('Это не документ DOCX.')
    if sum(entry.file_size for entry in infos) > 40 * 1024 * 1024:
        raise ValidationError('Документ слишком велик после распаковки.')
    for entry in infos:
        name = entry.filename.lower()
        if (entry.flag_bits & 1 or name.startswith(('/', '\\')) or '..' in PurePosixPath(name).parts
                or '\\' in name or ':' in name or 'vbaproject' in name or '/embeddings/' in name
                or name.endswith(('.exe', '.dll', '.bin'))):
            raise ValidationError('Документы с паролем, макросами или вложенными программами не поддерживаются.')
        if entry.file_size > 20 * 1024 * 1024 or entry.file_size > max(1024 * 1024, entry.compress_size * 200):
            raise ValidationError('Слишком сильно сжатая или большая часть DOCX.')


def inspect_docx(file):
    if Path(file.name).suffix.lower() != '.docx' or not 0 < file.size <= 20 * 1024 * 1024:
        raise ValidationError('Нужен непустой DOCX до 20 МБ.')
    try:
        file.seek(0)
        with ZipFile(file) as archive:
            validate_archive(archive)
            safe_xml(archive.read('word/document.xml'))
    except (BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError, KeyError) as exc:
        raise ValidationError('Не удалось прочитать DOCX. Сохраните его заново в Word.') from exc
    finally:
        file.seek(0)


def paragraph_text(node):
    parts = []
    for child in node.iter():
        if child.tag == W + 't':
            parts.append(child.text or '')
        elif child.tag in (W + 'br', W + 'cr'):
            parts.append('\n')
        elif child.tag == W + 'tab':
            parts.append(' ')
    return ''.join(parts).strip()


def read_docx(file):
    inspect_docx(file)
    warnings = []
    try:
        with ZipFile(file) as archive:
            document = safe_xml(archive.read('word/document.xml'))
            numbering = {}
            if 'word/numbering.xml' in archive.namelist():
                root = safe_xml(archive.read('word/numbering.xml'))
                abstracts = {}
                for abstract in root.findall(W + 'abstractNum'):
                    for level in abstract.findall(W + 'lvl'):
                        fmt = level.find(W + 'numFmt')
                        abstracts[(abstract.get(W + 'abstractNumId'), level.get(W + 'ilvl', '0'))] = fmt.get(W + 'val', '') if fmt is not None else ''
                for number in root.findall(W + 'num'):
                    abstract = number.find(W + 'abstractNumId')
                    if abstract is not None:
                        for level in range(10):
                            numbering[(number.get(W + 'numId'), str(level))] = abstracts.get((abstract.get(W + 'val'), str(level)), '')
            blocks = []
            body = document.find(W + 'body')
            if body is None:
                raise ValidationError('В документе не найден основной текст Word.')
            for child in body:
                if child.tag == W + 'p':
                    text = paragraph_text(child)
                    if not text:
                        continue
                    props = child.find(W + 'pPr')
                    number = props.find(W + 'numPr') if props is not None else None
                    fmt = ''
                    if number is not None:
                        ident, level = number.find(W + 'numId'), number.find(W + 'ilvl')
                        fmt = numbering.get((ident.get(W + 'val') if ident is not None else '', level.get(W + 'val') if level is not None else '0'), '')
                    style = props.find(W + 'pStyle') if props is not None else None
                    blocks.append((text, fmt, style.get(W + 'val', '') if style is not None else ''))
                elif child.tag == W + 'tbl':
                    warnings.append('Таблица перенесена строками текста. Проверьте разделение заданий и варианты ответа.')
                    for row in child.findall(W + 'tr'):
                        cells = [' / '.join(paragraph_text(p) for p in cell.findall(W + 'p')) for cell in row.findall(W + 'tc')]
                        blocks.append((' | '.join(cells), '', ''))
            if document.find('.//' + W + 'drawing') is not None or document.find('.//' + W + 'pict') is not None:
                warnings.append('Изображения не преобразуются в задания. Добавьте наглядную сцену вручную или оставьте задание текстовым.')
            if any('}oMath' in element.tag for element in document.iter()):
                warnings.append('Формулы Word не распознаются. Перепишите их обычным текстом и проверьте результат.')
            if len(blocks) > 2000 or sum(len(text) for text, _, _ in blocks) > 150000:
                raise ValidationError('В документе слишком много текста. Разделите его на несколько файлов.')
        tasks = []
        current = None
        preamble = []
        for text, fmt, style in blocks:
            # A DOCX paragraph may contain several manual line breaks.
            for line in text.splitlines():
                line = line.strip()
                start = re.match(r'^(?:(?:Задание|Вопрос)\s*\d{1,3}\s*[.):\-]?|\d{1,3}[.)])\s*(.+)$', line, re.I)
                option = re.match(r'^(?:[А-Яа-яA-Za-z][.)]|[•●▪–])\s+(.+)$', line)
                key = re.match(r'^(?:Ответ|Правильный ответ|Ключ)\s*:\s*(.+)$', line, re.I)
                hint = re.match(r'^Подсказка\s*:\s*(.+)$', line, re.I)
                if start or (fmt == 'decimal' and not option and not key):
                    current = {'prompt': start.group(1).strip() if start else line, 'options': [], 'key': '', 'hint': ''}
                    tasks.append(current)
                elif current and key:
                    current['key'] = key.group(1).strip()
                elif current and hint:
                    current['hint'] = hint.group(1).strip()
                elif current and (option or fmt in ('bullet', 'lowerLetter', 'upperLetter', 'lowerRoman', 'upperRoman')):
                    current['options'].append(option.group(1).strip() if option else line)
                elif current:
                    current['prompt'] += '\n' + line
                elif line:
                    preamble.append(line)
        if not tasks:
            tasks = [{'prompt': text, 'options': [], 'key': '', 'hint': ''} for text, _, style in blocks if style.lower() not in ('title', 'heading1')]
            warnings.append('Нумерация не найдена: отдельные абзацы предложены как задания. Проверьте границы и удалите лишнее.')
        if not tasks or len(tasks) > 100:
            raise ValidationError('Для импорта нужно от 1 до 100 текстовых заданий. Проверьте нумерацию или разделите файл.')
        result = []
        for index, task in enumerate(tasks, 1):
            options, key = task['options'], task['key']
            if options and re.fullmatch(r'[А-Яа-яA-Za-z][.)]?', key):
                alphabet = 'абвгдежзиклмнопрстуфхцчшщэюя' if key[0].lower() in 'абвгдежзиклмнопрстуфхцчшщэюя' else 'abcdefghijklmnopqrstuvwxyz'
                position = alphabet.find(key[0].lower())
                if 0 <= position < len(options):
                    key = options[position]
            kind = 'choice' if options else ('short' if key else 'text')
            if kind == 'choice' and key not in options:
                warnings.append(f'Задание {index}: выберите правильный вариант перед сохранением.')
                key = ''
            if len(task['prompt']) > 10000 or len(key) > 500 or len(task['hint']) > 500 or len(options) > 10:
                raise ValidationError(f'Задание {index} слишком велико. Сократите текст или число вариантов.')
            scene = {}
            expression = re.search(r'(?<!\d)(\d{1,2})\s*([+−-])\s*(\d{1,2})(?!\d)', task['prompt'])
            if expression:
                left, operation, right = int(expression[1]), expression[2], int(expression[3])
                if 1 <= left <= 12 and 1 <= right <= 12 and (left + right <= 20 if operation == '+' else right <= left):
                    scene = {'kind': 'addition' if operation == '+' else 'takeaway', 'left': left, 'right': right, 'symbol': 'star'}
            result.append({'id': f'import-{index}', 'title': task['prompt'][:75], 'prompt': task['prompt'],
                'kind': kind, 'options': options, 'correct_answer': key, 'hint': task['hint'], 'points': 1,
                'scene': scene, 'subject': 'Из Word', 'grade': 1, 'topic': 'Импорт'})
        return {'tasks': result, 'warnings': list(dict.fromkeys(warnings)), 'title': (preamble[0] if preamble else 'Работа из Word')[:150]}
    except (BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError, KeyError) as exc:
        raise ValidationError('Не удалось разобрать DOCX. Сохраните его заново или используйте образец.') from exc
    finally:
        file.seek(0)


def example_docx():
    paragraphs = ['Маленькие открытия', '1. Вычисли: 3 + 2.', 'А) 4', 'Б) 5', 'В) 6', 'Ответ: Б',
        'Подсказка: Посчитай звёзды в двух группах.', '2. Сколько слогов в слове «лиса»?', 'Ответ: 2',
        '3. Какое слово противоположно слову «большой»?', 'А) Маленький', 'Б) Высокий', 'В) Длинный', 'Ответ: А',
        '4. Что тебе нравится замечать во время прогулки?']
    xml = '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    xml += ''.join(f'<w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p>' for text in paragraphs)
    xml += '</w:body></w:document>'
    buffer = BytesIO()
    with ZipFile(buffer, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('_rels/.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/document.xml', xml)
    return buffer.getvalue()
