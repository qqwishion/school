from django.urls import path
from . import views
from . import studio_views

urlpatterns = [
    path('', views.dashboard, name='assessments'),
    path('new/', views.edit, name='assessment_create'),
    path('studio/', studio_views.studio, name='assessment_studio'),
    path('studio/build/', studio_views.build, name='assessment_build'),
    path('studio/import/', studio_views.import_word, name='assessment_import'),
    path('studio/example.docx', studio_views.word_example, name='assessment_word_example'),
    path('demo/', studio_views.demo, name='assessment_demo'),
    path('demo/check/', studio_views.demo_check, name='assessment_demo_check'),
    path('media/', views.media_library, name='assessment_media'),
    path('media/<int:pk>/', views.media_detail, name='assessment_media_detail'),
    path('join/', views.join, name='assessment_join'),
    path('work/<uuid:pk>/', views.work, name='assessment_work'),
    path('work/<uuid:pk>/save/', views.save_answers, name='assessment_save'),
    path('<int:pk>/', views.overview, name='assessment_detail'),
    path('<int:pk>/edit/', views.edit, name='assessment_edit'),
    path('<int:pk>/preview/', studio_views.preview, name='assessment_preview'),
    path('<int:pk>/launch/', views.launch, name='assessment_launch'),
    path('<int:pk>/copy/', views.copy_assessment, name='assessment_copy'),
    path('<int:pk>/share/', views.share_assessment, name='assessment_share'),
    path('<int:pk>/file/', views.attachment, name='assessment_file'),
    path('rooms/<int:pk>/', views.room, name='assessment_room'),
    path('rooms/<int:pk>/close/', views.close_room, name='assessment_close'),
    path('rooms/<int:pk>/export/', views.export, name='assessment_export'),
    path('review/<uuid:pk>/', views.review, name='assessment_review'),
]
