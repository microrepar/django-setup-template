from django.conf import settings
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import Error, connection
from django.http import JsonResponse
from django.template.response import TemplateResponse
from django.views import View

# Allowlist fixo em código do que o /admin/env-info/ exibe: por construção,
# nada fora dele aparece (SECRET_KEY, senha SMTP etc. ficam de fora). Rótulo
# legível ao lado do nome técnico; valor vazio aparece como "(não definida)".
ENV_INFO_VARS = {
    'SITE_NAME': 'Nome do sistema',
    'AMBIENTE': 'Ambiente lógico',
    'DEBUG': 'Modo debug',
    'EMAIL_BACKEND': 'Backend de e-mail',
    'DEFAULT_FROM_EMAIL': 'Remetente padrão de e-mail',
    'EMAIL_TIMEOUT': 'Timeout de e-mail',
    'SEND_TEST_EMAIL_TO': 'Redirect de teste de e-mail',
    'SEND_SUPPORT_EMAIL_TO': 'E-mails de suporte',
    'SITE_URL': 'URL do site',
}

# Unidade exibida ao FINAL do valor (não na linha do rótulo):
# "30 s". Só aparece quando há valor — "(não definida)" fica
# limpo.
ENV_INFO_UNIDADES = {
    'EMAIL_TIMEOUT': 's',
}


class EnvInfoView(View):
    """Configuração não sensível do .env, somente para superusuário.

    Vive no admin porque é onde a equipe operacional já olha — mas o admin
    aceita staff comum, então o gate aqui é mais estreito: superusuário.
    Somente leitura; o .env segue sendo a fonte da verdade.
    """

    def get(self, request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied(
                'Somente superusuário pode ver a configuração do ambiente.'
            )
        itens = [
            {'nome': nome, 'rotulo': rotulo, 'valor': self._valor(nome)}
            for nome, rotulo in ENV_INFO_VARS.items()
        ]
        # TemplateResponse + each_context (em vez de render puro): injeta
        # has_permission (cabeçalho do admin) e available_apps (sidebar) —
        # sem isso, o cabeçalho do admin some na página
        contexto = {
            **admin.site.each_context(request),
            'title': 'Configuração do ambiente',
            'itens': itens,
        }
        return TemplateResponse(request, 'admin/env_info.html', contexto)

    @staticmethod
    def _valor(nome):
        valor = getattr(settings, nome, None)
        if valor in (None, ''):
            return '(não definida)'
        # listas (ex.: SEND_SUPPORT_EMAIL_TO) saem legíveis, nunca como a
        # representação Python
        if isinstance(valor, list):
            return ', '.join(str(item) for item in valor) or '(não definida)'
        texto = str(valor)
        unidade = ENV_INFO_UNIDADES.get(nome)
        return f'{texto} {unidade}' if unidade else texto


class HealthView(View):
    """Endpoint de saúde: verifica a conectividade com o banco de dados."""

    def get(self, request, *args, **kwargs):
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
                cursor.fetchone()
        except Error:
            return JsonResponse({'status': 'error'}, status=500)
        return JsonResponse({'status': 'ok'})
