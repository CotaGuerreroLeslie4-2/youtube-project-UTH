from django.urls import path
from . import views

app_name = 'videos'  # Namespace para URLs

urlpatterns = [
    # ========== PÁGINAS PRINCIPALES ==========
    path('', views.inicio, name='inicio'),
    
    # ========== OAUTH YOUTUBE ==========
    path('oauth/autorize/', views.oauth_autorize, name='oauth_autorize'),
    path('oauth/callback/', views.oauth_callback, name='oauth_callback'),
    
    # ========== GESTIÓN DE VIDEOS ==========
    path('buscar/', views.buscar_videos, name='buscar_videos'),
    path('video/<str:video_id>/', views.detalle_video, name='detalle_video'),
    path('mis-videos/', views.mis_videos, name='mis_videos'),
    
    # ========== SUBIR VIDEOS ==========
    path('subir/', views.subir_video, name='subir_video'),
    path('subir/procesar/', views.procesar_subida, name='procesar_subida'),
]

