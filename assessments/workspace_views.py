from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache

from library.models import User
from .models import Assessment, AssessmentFolder


class FolderForm(forms.Form):
    name = forms.CharField(max_length=60)

    def clean_name(self):
        value = ' '.join(self.cleaned_data['name'].split())
        if not value:
            raise forms.ValidationError('Введите название папки.')
        return value


@login_required
@require_POST
@never_cache
def create_folder(request):
    form = FolderForm(request.POST)
    if not form.is_valid():
        messages.error(request,'Название папки должно содержать от 1 до 60 символов.')
        return redirect('assessments')
    name = form.cleaned_data['name']
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        existing = AssessmentFolder.objects.filter(owner=request.user,name_key=name.casefold()).first()
        if existing:
            folder = existing
        else:
            if request.user.assessment_folders.count() >= 30:
                messages.error(request,'Можно создать до 30 папок.')
                return redirect('assessments')
            folder = AssessmentFolder.objects.create(owner=request.user,name=name)
    return redirect(reverse('assessments')+'?folder='+str(folder.pk))


@login_required
@require_POST
@never_cache
def delete_folder(request, pk):
    get_object_or_404(AssessmentFolder,pk=pk,owner=request.user).delete()
    messages.success(request,'Папка удалена. Все работы остались в кабинете.')
    return redirect('assessments')


@login_required
@require_POST
@never_cache
def move_work(request, pk):
    with transaction.atomic():
        item = get_object_or_404(Assessment.objects.select_for_update(),pk=pk,owner=request.user)
        folder_id = request.POST.get('folder','')
        if folder_id:
            if not folder_id.isdecimal():
                messages.error(request,'Выберите папку из списка.')
                return redirect('assessment_detail',pk=pk)
            item.folder = get_object_or_404(AssessmentFolder,pk=folder_id,owner=request.user)
        else:
            item.folder = None
        item.save(update_fields=['folder'])
    messages.success(request,'Папка работы обновлена.')
    return redirect('assessment_detail',pk=pk)
