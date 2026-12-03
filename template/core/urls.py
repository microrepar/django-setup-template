from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from accounts.forms import AdminLoginForm
from shared.views import EnvInfoView, HealthView

# A identidade do admin é a marca do sistema, não a do framework: título
# da aba e cabeçalho das páginas do admin (o default é "Administração do
# Django").
admin.site.site_title = settings.SITE_NAME
admin.site.site_header = settings.SITE_NAME
# Login do admin com mensagem clara para credenciais corretas sem staff
# (ver accounts.forms.AdminLoginForm).
admin.site.login_form = AdminLoginForm

urlpatterns = [
    # Antes de admin.site.urls: o catch-all do admin casa com qualquer rota
    # sob /admin/ e engoliria a rota se ela viesse depois. O admin_view dá a
    # anônimos o redirect ao login do admin; o gate de superusuário fica na
    # própria view (staff comum recebe 403).
    path('admin/env-info/', admin.site.admin_view(EnvInfoView.as_view()), name='admin-env-info'),
    path('admin/', admin.site.urls),
    # A raiz só aponta para o login do admin: não há home pública.
    path('', RedirectView.as_view(pattern_name='admin:login', permanent=False)),
    path('health/', HealthView.as_view(), name='health'),
    # Reset e ativação de cadastro: tudo em accounts.urls.
    path('accounts/', include('accounts.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
