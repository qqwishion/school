"""Public demo URLs. Private media still goes through the application checks."""
from django.conf import settings
from django.urls import path
from django.views.static import serve

from .urls import urlpatterns as application_urls

urlpatterns = [entry for entry in application_urls if str(entry.pattern) != 'admin/']


def preview_static(request, path):
    return serve(request, path, document_root=settings.STATIC_ROOT)


urlpatterns += [path('static/<path:path>', preview_static)]
