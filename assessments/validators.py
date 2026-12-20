from django.core.exceptions import ValidationError


def validate_scene(value):
    if value == {}:
        return
    if not isinstance(value, dict) or set(value) != {'kind', 'left', 'right', 'symbol'}:
        raise ValidationError('Некорректная наглядная сцена.')
    if value['kind'] not in ('count', 'addition', 'takeaway', 'compare') or value['symbol'] not in ('star', 'block', 'apple'):
        raise ValidationError('Неизвестный тип сцены или предмета.')
    left, right = value['left'], value['right']
    if type(left) is not int or type(right) is not int or not 1 <= left <= 12 or not 0 <= right <= 12:
        raise ValidationError('В каждой группе допустимо до 12 предметов; в первой нужен хотя бы один.')
    if value['kind'] == 'count' and right != 0:
        raise ValidationError('Для счёта используется только первая группа.')
    if value['kind'] == 'takeaway' and right > left:
        raise ValidationError('Нельзя убрать больше предметов, чем было.')
    if value['kind'] in ('addition', 'compare') and (right == 0 or left + right > 20):
        raise ValidationError('Нужны две непустые группы, не больше 20 предметов вместе.')
