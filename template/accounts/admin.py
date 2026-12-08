from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import AdminPasswordChangeForm
from django.contrib.auth.models import Group
from django.contrib.auth.tokens import default_token_generator
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from simple_history.admin import SimpleHistoryAdmin

from shared.admin import MOTIVO_TROCA_SENHA, AdminComMotivoDeMudanca
from shared.email_backends import quota_chain_available
from shared.tasks import send_email_task

from .forms import AdminUserCreationForm, UserChangeForm
from .models import User


class FormTrocaDeSenhaComMotivo(AdminPasswordChangeForm):
    """A tela 'Alterar senha' do admin salva direto no form — sem passar
    pelo save_model — e a troca ficaria com Change reason None no
    histórico. O motivo é marcado na instância antes do save."""

    def save(self, commit=True):
        self.user._change_reason = MOTIVO_TROCA_SENHA
        return super().save(commit=commit)


@admin.action(description='Enviar e-mail de boas-vindas com link de acesso')
def enviar_email_acesso(modeladmin, request, queryset):
    """Entrega o acesso da conta criada no admin SEM senha no e-mail.

    O link dentro da mensagem é o de definição de senha do fluxo "Esqueci
    minha senha" (mesmo gerador de token): a pessoa define a senha dela
    no link e a provisória nunca precisa sair do servidor. Concluir a
    definição também marca o e-mail como verificado (fallback natural do
    fluxo de reset). O disparo leva o operador (request.user): a linha do
    log de envios nasce com a autoria do clique.

    Pulos com relato honesto: conta desativada (o próprio Django se
    recusa a enviar reset para ela) e conta sem permissão de equipe (a
    única porta do sistema é o admin) não recebem e-mail — prometer
    acesso que não abre é pior que não enviar. Cota de envios: gate
    síncrono pelo total do lote, no mesmo espírito do cadastro e do
    reset público; falha de entrega fica visível no log de envios
    (tipo 'boas_vindas', alerta de falha e digest diário).
    """
    inativos = queryset.filter(is_active=False).count()
    sem_equipe = queryset.filter(is_active=True, is_staff=False).count()
    destinatarios = queryset.filter(is_active=True, is_staff=True)

    if destinatarios and not quota_chain_available(destinatarios.count()):
        modeladmin.message_user(
            request,
            'A capacidade diária de envios do sistema foi esgotada. '
            'Nenhum e-mail foi enfileirado — tente novamente amanhã.',
            messages.ERROR,
        )
        return

    for user in destinatarios:
        contexto = {
            'user': user,
            'site_name': settings.SITE_NAME,
            'site_url': settings.SITE_URL,
            'uid': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': default_token_generator.make_token(user),
        }
        send_email_task.delay(
            render_to_string('registration/boas_vindas_subject.txt', contexto).strip(),
            render_to_string('registration/boas_vindas_email.html', contexto),
            [user.email],
            tipo='boas_vindas',
            destinatario_id=user.pk,
            operador_id=request.user.pk,
        )

    ignorados = []
    if sem_equipe:
        ignorados.append(f'{sem_equipe} sem permissão de equipe')
    if inativos:
        ignorados.append(f"{inativos} desativado{'s' if inativos != 1 else ''}")
    relato_ignorados = ''
    if ignorados:
        relato_ignorados = f" Ignorados: {', '.join(ignorados)}."
    if sem_equipe:
        # Orientação anexada só ao motivo que ela resolve: quem está
        # desativado precisa de outra ação (reativar a conta), não desta.
        # "membro da equipe" é o rótulo do campo is_staff na tela do admin.
        relato_ignorados += (
            ' Para liberar o acesso, marque a opção membro da equipe na conta.'
        )
    if destinatarios:
        # "enfileirado", não "enviado": o disparo real é do worker e fica
        # registrado no log de envios. Os endereços vão na mensagem para o
        # feedback imediato — "acabei de enviar para quem?" não pode exigir
        # lembrar nem consultar: é a mesma tela que a lista de usuários
        # (staff), mesmos endereços já visíveis ali.
        n = len(destinatarios)
        enderecos = ', '.join(user.email for user in destinatarios)
        modeladmin.message_user(
            request,
            f"E-mail de boas-vindas enfileirado para {n} usuário{'s' if n != 1 else ''}: "
            f'{enderecos}.{relato_ignorados}',
        )
    else:
        modeladmin.message_user(request, f'Nenhum e-mail enviado.{relato_ignorados}')


@admin.register(User)
class UserAdmin(AdminComMotivoDeMudanca, SimpleHistoryAdmin, BaseUserAdmin):
    actions = [enviar_email_acesso]
    ordering = ('email',)
    # nome do atributo no Django 5.2 (não é password_change_form)
    change_password_form = FormTrocaDeSenhaComMotivo
    list_display = ('email', 'first_name', 'last_name', 'activation_email_failed', 'is_staff')
    list_filter = ('email_verified', 'activation_email_failed', 'is_staff')
    search_fields = ('email', 'first_name', 'last_name')
    form = UserChangeForm
    add_form = AdminUserCreationForm
    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Informações pessoais', {'fields': ('first_name', 'last_name')}),
        (
            'Permissões',
            {
                'fields': (
                    'email_verified',
                    'activation_email_failed',
                    'is_active',
                    'is_staff',
                    'is_superuser',
                    'groups',
                    'user_permissions',
                )
            },
        ),
        ('Datas importantes', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (
            None,
            {
                'classes': ('wide',),
                'fields': ('email', 'first_name', 'last_name', 'password1', 'password2'),
            },
        ),
    )

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        # O AdminUserCreationForm (add_form) consulta request.user.is_superuser
        # para dispensar o gate de cota quando quem cria é superuser.
        # modelform_factory gera uma classe NOVA a cada chamada: o atributo
        # não vaza entre requests.
        form.request = request
        return form


# A Group já vem registrada pelo admin do django.contrib.auth: sai e volta
# com o SimpleHistoryAdmin (histórico com usuário, no changeform de grupo).
admin.site.unregister(Group)


@admin.register(Group)
class GroupAdmin(AdminComMotivoDeMudanca, SimpleHistoryAdmin, BaseGroupAdmin):
    pass
