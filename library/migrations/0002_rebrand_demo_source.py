from django.db import migrations


OLD_SOURCE = 'Авторский демонстрационный текст, подготовленный для проекта «Шаг» с помощью ИИ.'
NEW_SOURCE = 'Авторский демонстрационный текст, подготовленный для проекта «Орбита» с помощью ИИ.'


def forwards(apps, schema_editor):
    apps.get_model('library', 'Material').objects.using(schema_editor.connection.alias).filter(
        status='demo', source=OLD_SOURCE).update(source=NEW_SOURCE)


def backwards(apps, schema_editor):
    apps.get_model('library', 'Material').objects.using(schema_editor.connection.alias).filter(
        status='demo', source=NEW_SOURCE).update(source=OLD_SOURCE)


class Migration(migrations.Migration):
    dependencies = [('library', '0001_initial')]
    operations = [migrations.RunPython(forwards, backwards)]
