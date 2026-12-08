from typing import ClassVar

from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import (
    AuthenticationForm as DjangoAuthenticationForm,
)
from django.contrib.auth.forms import (
    PasswordResetForm as DjangoPasswordResetForm,
)
from django.contrib.auth.forms import (
    UserChangeForm as DjangoUserChangeForm,
)
from django.contrib.auth.forms import (
    UserCreationForm,
)
from django.template.loader import render_to_string

from shared.email_backends import quota_chain_available
from shared.tasks import send_email_task

from .models import User


class AdminLoginForm(AdminAuthenticationForm):
    """Login do admin com mensagem honesta para conta ativa sem staff.

    E-mail não verificado (sem staff) recebe o aviso de ativação pendente
    antes do aviso de falta de equipe — o problema real vem primeiro.

    O formulário padrão do admin responde a credenciais CORRETAS de um
    não-staff com o mesmo texto de credenciais erradas ("insira um e-mail e
    senha corretos para uma conta de equipe"), que parece senha perdida e
    induz redefinição à toa. A mensagem explícita só alcança quem já provou
    posse das credenciais — a revelação da existência da conta não abre
    caminho a ninguém que não a tenha.
    """

    def confirm_login_allowed(self, user):
        # AdminAuthenticationForm.confirm_login_allowed levantaria o erro
        # genérico de credenciais para ativo-não-staff; chamamos só o elo da
        # AuthenticationForm (mensagem de conta desativada) e tratamos os
        # demais casos aqui.
        DjangoAuthenticationForm.confirm_login_allowed(self, user)
        # O gate de verificação vem antes do de staff: para a conta sem
        # e-mail verificado, o problema real é a ativação pendente — a
        # mensagem de falta de equipe induziria a pedir uma liberação que
        # não resolve nada. Staff passa: contas de createsuperuser nascem
        # sem e-mail verificado e não podem ficar trancadas fora do admin.
        if not user.email_verified and not user.is_staff:
            raise forms.ValidationError(
                'A sua conta ainda não foi ativada. Acesse o link enviado para o e-mail '
                'informado no cadastro para ativar a conta.',
                code='email_not_verified',
            )
        if user.is_staff:
            return
        raise forms.ValidationError(
            'Você ainda não tem permissão de acesso ao sistema. '
            'Solicite a liberação a um administrador.',
            code='no_staff_permission',
        )


class AuthenticationForm(DjangoAuthenticationForm):
    """Login exige e-mail verificado pelo link do cadastro.

    Sem isso, qualquer pessoa cria conta com o e-mail de outra e entra
    nela sem nunca ter provado posse do endereço.
    """

    error_messages: ClassVar[dict] = {
        **DjangoAuthenticationForm.error_messages,
        'invalid_login': 'E-mail ou senha inválidos.',
    }

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        # Staff/superuser passa direto: contas criadas por management command
        # (createsuperuser) nascem sem e-mail verificado e não podem ficar
        # trancadas fora do admin.
        if not user.email_verified and not user.is_staff:
            raise forms.ValidationError(
                'A sua conta ainda não foi ativada. Acesse o link enviado para o '
                'e-mail informado no cadastro para ativar a conta.',
                code='email_not_verified',
            )


class PasswordResetForm(DjangoPasswordResetForm):
    """E-mail de reset enfileirado no Celery — o envio não bloqueia a requisição."""

    def clean(self):
        cleaned_data = super().clean()
        # O probe da cota só importa com o formulário válido: sem isso, todo
        # submit inválido gastaria uma consulta ao Google.
        if self.errors:
            return cleaned_data
        # Gate síncrono: sem cota na fila de envio, recusa na hora — o
        # usuário não pode ver "enviamos" de um e-mail que vai morrer no
        # worker. A recusa é igual existindo ou não a conta: cota é
        # ortogonal, não vaza existência de e-mail.
        if not quota_chain_available():
            raise forms.ValidationError(
                'A capacidade diária de envios do sistema foi esgotada. '
                'Tente novamente amanhã.',
                code='quota_exhausted',
            )
        return cleaned_data

    def send_mail(
        self,
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name=None,
    ):
        subject = render_to_string(subject_template_name, context)
        # uma linha única, como o formulário padrão do Django
        subject = ''.join(subject.splitlines()).strip()
        body = render_to_string(email_template_name, context)
        # destinatario_id liga a linha do log à conta: "o link de reset
        # chegou?" vira pergunta respondível por conta, falha ou sucesso
        send_email_task.delay(
            subject, body, [to_email],
            tipo='reset', destinatario_id=context['user'].pk,
        )


class UserChangeForm(DjangoUserChangeForm):
    """O padrão referencia o User do auth.models; amarramos ao nosso."""

    class Meta(DjangoUserChangeForm.Meta):
        model = User
        fields = '__all__'


class SignupForm(UserCreationForm):
    """Cadastro público (só existe com DEBUG): a conta depende do e-mail
    de ativação — sem cota na fila de envio, a conta nem nasce."""

    email = forms.EmailField(label='E-mail')

    class Meta:
        model = User
        fields = ('email', 'first_name', 'last_name')
        labels: ClassVar[dict] = {
            'first_name': 'Nome',
            'last_name': 'Sobrenome',
        }

    def clean_email(self):
        # Normaliza antes da checagem de unicidade do ModelForm.
        return self.cleaned_data['email'].lower()

    def clean(self):
        cleaned_data = super().clean()
        # O probe da cota só importa com o formulário válido: sem isso, todo
        # submit inválido gastaria uma consulta ao Google.
        if self.errors:
            return cleaned_data
        self.checar_cota()
        return cleaned_data

    def checar_cota(self):
        # Gate síncrono: sem cota na fila de envio, a conta nem nasce —
        # cadastro sem e-mail de ativação é conta morta.
        if not quota_chain_available():
            raise forms.ValidationError(
                'A capacidade diária de cadastros do sistema foi esgotada. '
                'Tente novamente amanhã.',
                code='quota_exhausted',
            )


class AdminUserCreationForm(SignupForm):
    """Criação de usuário pelo admin (add_form do UserAdmin) — um papel
    que o formulário do cadastro público não acumula mais.

    O admin não dispara e-mail de ativação: a conta nasce com a senha
    definida no formulário. A isenção de cota é do superuser (decisão
    0.8.0, fixada em test_admin_user_creation.py); criadores não
    superuser seguem no gate. request chega via UserAdmin.get_form.
    """

    def checar_cota(self):
        request = getattr(self, 'request', None)
        if request is not None and request.user.is_superuser:
            return
        super().checar_cota()
