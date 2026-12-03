from django.conf import settings
from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.generic import TemplateView

from . import views
from .forms import PasswordResetForm

urlpatterns = [
    path('signup/', views.SignupView.as_view(), name='signup'),
    # Fluxo de redefinição de senha. Login, logout, perfil e troca de senha
    # ficam no admin (/admin/) — o app não tem páginas para usuário logado.
    # extra_email_context sobrescreve o site_name que o Django monta com o
    # host da requisição (RequestSite, sem django.contrib.sites): o título
    # do e-mail carrega a marca da aplicação, não o endereço de acesso.
    path(
        'password_reset/',
        auth_views.PasswordResetView.as_view(
            form_class=PasswordResetForm,
            extra_email_context={'site_name': settings.SITE_NAME},
        ),
        name='password_reset',
    ),
    path('password_reset/done/', auth_views.PasswordResetDoneView.as_view(), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', views.PasswordResetConfirmView.as_view(), name='password_reset_confirm'),
    path('reset/done/', auth_views.PasswordResetCompleteView.as_view(), name='password_reset_complete'),
    path(
        'activate/sent/',
        TemplateView.as_view(template_name='registration/activation_sent.html'),
        name='activation_sent',
    ),
    path(
        'activate/<uidb64>/<token>/',
        views.ActivationView.as_view(),
        name='activation_confirm',
    ),
]
