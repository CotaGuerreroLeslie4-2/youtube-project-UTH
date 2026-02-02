import os
import mimetypes
from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.core.paginator import Paginator
from django.core.files.storage import FileSystemStorage
from django.utils import timezone

# Google API Client
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

# Modelos locales
from .models import Video


def inicio(request):
    """Dashboard principal con videos destacados"""
    videos = Video.objects.all().order_by('-fecha_publicacion')[:12]
    contexto = {
        'videos': videos,
        'total_videos': Video.objects.count(),
        'total_views': sum(v.vistas for v in videos),
        'total_likes': sum(v.likes for v in videos),
    }
    return render(request, 'videos/inicio.html', contexto)


def oauth_autorize(request):
    """Inicia el flujo OAuth leyendo client_secrets.json"""
    try:
        if not os.path.exists(settings.CLIENT_SECRETS_FILE):
            messages.error(request, "No se encontró el archivo client_secrets.json")
            return redirect('videos:inicio')

        flow = Flow.from_client_secrets_file(
            settings.CLIENT_SECRETS_FILE,
            scopes=settings.YOUTUBE_SCOPES,
            redirect_uri=settings.GOOGLE_REDIRECT_URI
        )
        
        authorization_url, state = flow.authorization_url(
            access_type='offline',
            include_granted_scopes='true',
            prompt='consent'
        )
        
        request.session['oauth_state'] = state
        print(f"STATE = {state}")
        return redirect(authorization_url)
    except Exception as e:
        messages.error(request, f"Error iniciando autorización: {str(e)}")
        print(f"❌ ERROR CRÍTICO: {str(e)}")
        return redirect('videos:inicio')


def oauth_callback(request):
    """Recibe código, obtiene tokens y LOGUEA al usuario en Django"""
    state = request.session.get('oauth_state')
    
    if not state:
        messages.error(request, "Falta el estado de la sesión OAuth.")
        return redirect('videos:inicio')

    try:
        flow = Flow.from_client_secrets_file(
            settings.CLIENT_SECRETS_FILE,
            scopes=settings.YOUTUBE_SCOPES,
            state=state,
            redirect_uri=settings.GOOGLE_REDIRECT_URI
        )
        
        authorization_response = request.build_absolute_uri()
        flow.fetch_token(authorization_response=authorization_response)
        credentials = flow.credentials
        
        # Obtener info del perfil de Google
        user_info_service = build('oauth2', 'v2', credentials=credentials)
        user_info = user_info_service.userinfo().get().execute()
        
        email = user_info.get('email')
        if not email:
            messages.error(request, "Google no proporcionó un email.")
            return redirect('videos:inicio')

        # Lógica de Login en Django
        user, created = User.objects.get_or_create(
            username=email,
            defaults={
                'email': email,
                'first_name': user_info.get('given_name', ''),
                'last_name': user_info.get('family_name', '')
            }
        )

        login(request, user, backend='django.contrib.auth.backends.ModelBackend')

        # Guardar credenciales en la sesión
        request.session['youtube_credentials'] = {
            'token': credentials.token,
            'refresh_token': credentials.refresh_token,
            'token_uri': credentials.token_uri,
            'client_id': credentials.client_id,
            'client_secret': credentials.client_secret,
            'scopes': credentials.scopes
        }
        
        messages.success(request, f'✅ Bienvenido {user.first_name}! Conectado con YouTube.')
        return redirect('videos:mis_videos') 
        
    except Exception as e:
        messages.error(request, f'❌ Error OAuth: {str(e)}')
        return redirect('videos:inicio')


def buscar_videos(request):
    """Busca videos en YouTube por palabra clave"""
    query = request.GET.get('q', '')
    resultados = []
    
    if query:
        youtube = build(
            settings.YOUTUBE_API_SERVICE_NAME,
            settings.YOUTUBE_API_VERSION,
            developerKey=settings.YOUTUBE_API_KEY
        )
        
        search_response = youtube.search().list(
            q=query,
            part='id,snippet',
            type='video',
            maxResults=20
        ).execute()
        
        resultados = search_response.get('items', [])
    
    return render(request, 'videos/buscar.html', {
        'query': query,
        'resultados': resultados
    })


@login_required
def procesar_subida(request):
    """Procesa la subida del archivo a YouTube"""
    if request.method != 'POST':
        return redirect('videos:subir_video')

    if 'video' not in request.FILES:
        messages.error(request, "❌ No seleccionaste ningún archivo.")
        return redirect('videos:subir_video')

    creds_data = request.session.get('youtube_credentials')
    if not creds_data:
        return redirect('videos:oauth_autorize')

    file_path = None 

    try:
        video_file = request.FILES['video']
        fs = FileSystemStorage()
        filename = fs.save(video_file.name, video_file)
        file_path = fs.path(filename) 

        credentials = Credentials(**creds_data)
        youtube = build('youtube', 'v3', credentials=credentials)

        body = {
            'snippet': {
                'title': request.POST.get('titulo'),
                'description': request.POST.get('descripcion'),
                'categoryId': request.POST.get('categoria', '27')
            },
            'status': {
                'privacyStatus': request.POST.get('privacidad', 'private')
            }
        }

        mimetype, _ = mimetypes.guess_type(file_path)
        if not mimetype:
            mimetype = 'application/octet-stream'

        with open(file_path, 'rb') as f:
            media = MediaIoBaseUpload(f, mimetype=mimetype, chunksize=-1, resumable=True)
            request_upload = youtube.videos().insert(
                part='snippet,status',
                body=body,
                media_body=media
            )
            response = request_upload.execute()
        
        # Guardar en Base de Datos local
        Video.objects.create(
            youtube_id=response['id'],
            titulo=request.POST.get('titulo'),
            descripcion=request.POST.get('descripcion'),
            url_video=f"https://www.youtube.com/watch?v={response['id']}",
            url_thumbnail=f"https://img.youtube.com/vi/{response['id']}/mqdefault.jpg",
            fecha_publicacion=timezone.now(),
            categoria=request.POST.get('categoria', '27'),
            vistas=0, likes=0, comentarios=0
        )

        messages.success(request, '✅ Video subido exitosamente.')
        return redirect('videos:mis_videos')

    except Exception as e:
        print(f"❌ ERROR CRÍTICO: {str(e)}")
        messages.error(request, f'Error al subir: {str(e)}')
        return redirect('videos:subir_video')

    finally:
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception as e:
                print(f"⚠️ No se pudo borrar el archivo temporal: {e}")


def detalle_video(request, video_id):
    # Buscamos usando el campo youtube_id de tu modelo
    video = get_object_or_404(Video, youtube_id=video_id)
    
    # Procesamos las etiquetas aquí (convertir texto "tag1, tag2" a lista ["tag1", "tag2"])
    etiquetas_list = []
    if video.etiquetas:
        etiquetas_list = [tag.strip() for tag in video.etiquetas.split(',')]

    return render(request, 'videos/detalle_video.html', {
        'video': video,
        'etiquetas_list': etiquetas_list  # Pasamos la lista limpia al template
    })

def mis_videos(request):
    query_set = Video.objects.all()

    query_busqueda = request.GET.get('buscar')
    if query_busqueda:
        query_set = query_set.filter(titulo__icontains=query_busqueda)

    categoria_filtro = request.GET.get('categoria')
    if categoria_filtro:
        query_set = query_set.filter(categoria=categoria_filtro)

    totales = query_set.aggregate(
        total_vistas=Sum('vistas'),
        total_likes=Sum('likes'),
        total_comentarios=Sum('comentarios')
    )

    paginator = Paginator(query_set, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'videos/mis_videos.html', {
        'videos': page_obj,
        'total_views': totales['total_vistas'] or 0,
        'total_likes': totales['total_likes'] or 0,
        'total_comments': totales['total_comentarios'] or 0,
    })


def subir_video(request):
    return render(request, 'videos/subir_video.html')

