from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import AdminPasswordChangeForm
from django.contrib.auth.models import Group
from simple_history.admin import SimpleHistoryAdmin

from shared.admin import MOTIVO_TROCA_SENHA, AdminComMotivoDeMudanca

from .forms import SignupForm, UserChangeForm
from .models import User


class FormTrocaDeSenhaComMotivo(AdminPasswordChangeForm):
    """A tela 'Alterar senha' do admin salva direto no form — sem passar
    pelo save_model — e a troca ficaria com Change reason None no
    histórico. O motivo é marcado na instância antes do save."""

    def save(self, commit=True):
        self.user._change_reason = MOTIVO_TROCA_SENHA
        return super().save(commit=commit)


@admin.register(User)
class UserAdmin(AdminComMotivoDeMudanca, SimpleHistoryAdmin, BaseUserAdmin):
    ordering = ('email',)
    # nome do atributo no Django 5.2 (não é password_change_form)
    change_password_form = FormTrocaDeSenhaComMotivo
    list_display = ('email', 'first_name', 'last_name', 'activation_email_failed', 'is_staff')
    list_filter = ('email_verified', 'activation_email_failed', 'is_staff')
    search_fields = ('email', 'first_name', 'last_name')
    form = UserChangeForm
    add_form = SignupForm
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
        # O SignupForm (add_form) consulta request.user.is_superuser para
        # dispensar o gate de cota do cadastro público quando quem cria é
        # superuser. modelform_factory gera uma classe NOVA a cada chamada:
        # o atributo não vaza entre requests.
        form.request = request
        return form


# A Group já vem registrada pelo admin do django.contrib.auth: sai e volta
# com o SimpleHistoryAdmin (histórico com usuário, no changeform de grupo).
admin.site.unregister(Group)


@admin.register(Group)
class GroupAdmin(AdminComMotivoDeMudanca, SimpleHistoryAdmin, BaseGroupAdmin):
    pass
