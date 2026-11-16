from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard, name='assessments'),
    path('new/', views.edit, name='assessment_create'),
    path('join/', views.join, name='assessment_join'),
    path('work/<uuid:pk>/', views.work, name='assessment_work'),
    path('work/<uuid:pk>/save/', views.save_answers, name='assessment_save'),
    path('<int:pk>/', views.overview, name='assessment_detail'),
    path('<int:pk>/edit/', views.edit, name='assessment_edit'),
    path('<int:pk>/launch/', views.launch, name='assessment_launch'),
    path('<int:pk>/copy/', views.copy_assessment, name='assessment_copy'),
    path('<int:pk>/file/', views.attachment, name='assessment_file'),
    path('rooms/<int:pk>/', views.room, name='assessment_room'),
    path('rooms/<int:pk>/close/', views.close_room, name='assessment_close'),
    path('rooms/<int:pk>/export/', views.export, name='assessment_export'),
    path('review/<uuid:pk>/', views.review, name='assessment_review'),
]
