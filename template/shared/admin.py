from datetime import timedelta

from django.contrib import admin
from django.core.exceptions import FieldDoesNotExist
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from simple_history.models import SIMPLE_HISTORY_REVERSE_ATTR_NAME

from .models import LogEnvio

# Rótulo da troca de senha pela tela do admin (FormTrocaDeSenhaComMotivo,
# accounts/admin.py). A senha é excluída do snapshot do histórico — a
# coluna Changes não tem valores para o diff; quem exibe o histórico usa
# esta constante para apresentar a linha mascarada no lugar.
MOTIVO_TROCA_SENHA = 'Alterado: Senha'


@admin.register(LogEnvio)
class LogEnvioAdmin(admin.ModelAdmin):
    """Observabilidade dos envios: somente leitura — log é auditoria.

    A linha responde "qual envio foi esse?": o destinatário aparece como
    link para a ficha da conta (falha e sucesso), e a busca aceita o
    e-mail — "enviei para o João?" é respondida aqui, sem cruzar telas.
    O operador (quem acionou a action) vem junto: a lista e a ficha
    mostram os dois vínculos, e a ficha exibe também a data de criação —
    a linha responde sozinha QUANDO aconteceu e QUEM acionou.
    """

    list_display = (
        'created_at', 'operador_curto', 'tipo', 'destinatario_curto',
        'status', 'erro_curto',
    )
    list_filter = ('status', 'tipo')
    search_fields = ('destinatario__email', 'operador__email')
    ordering = ('-created_at',)
    # A ficha (changeform) é o detalhe da auditoria: 100% readonly — nem
    # edição existe (o log não se altera). Sem estes campos explícitos, o
    # changeform mostraria só os campos do form: created_at é auto_now_add
    # (não entra no form) e os vínculos renderizariam cru, sem link.
    readonly_fields = (
        'created_at', 'operador_curto', 'tipo', 'destinatario_curto',
        'status', 'erro',
    )
    fieldsets = (
        (
            None,
            {
                'fields': (
                    'created_at', 'operador_curto', 'tipo',
                    'destinatario_curto', 'status', 'erro',
                ),
            },
        ),
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='destinatário')
    def destinatario_curto(self, obj):
        if not obj.destinatario_id:
            return '—'
        url = reverse('admin:accounts_user_change', args=[obj.destinatario_id])
        return format_html('<a href="{}">{}</a>', url, obj.destinatario.email)

    @admin.display(description='operador')
    def operador_curto(self, obj):
        if not obj.operador_id:
            return '—'
        url = reverse('admin:accounts_user_change', args=[obj.operador_id])
        return format_html('<a href="{}">{}</a>', url, obj.operador.email)

    @admin.display(description='erro')
    def erro_curto(self, obj):
        return obj.erro[:80] if obj.erro else '—'


class AdminComMotivoDeMudanca:
    """Histórico nos admins com django-simple-history, com os acabamentos
    que o pacote não traz:

    1. Motivo AUTOMÁTICO (sem campo no changeform): a coluna Change
       reason recebe 'Criado via admin' na criação e 'Alterado: <campos
       alterados>' na edição — o pacote só grava motivo se quem salva
       declarar _change_reason.
    2. Estado inicial retroativo: registro que nasceu antes do histórico
       ganha, na primeira edição pelo admin, uma linha de criação com o
       estado REAL de antes (capturado antes do save, ver
       _registrar_estado_inicial) — a timeline fica completa e o estado
       inicial é exibido e restaurável.

    Exige que o model tenha o manager `history` (só os rastreados o usam).
    """

    _TOLERANCIA_CRIACAO = timedelta(seconds=60)

    def set_history_delta_changes(
        self, request, historical_records, foreign_keys_are_objs=True,
    ):
        """A linha mais antiga ganha o diff contra o estado vazio, com duas
        guardas: (a) prev_record — na paginação, a primeira linha de uma
        página intermediária tem anterior real; (b) criação DE FATO — sem
        timestamp de criação coincidente (Grupo), mantém o comportamento
        nativo. Por fim, None vira 'None' visível em todas as linhas."""
        super().set_history_delta_changes(
            request, historical_records, foreign_keys_are_objs,
        )
        registros = list(historical_records)
        if not registros:
            return
        # ANTES das guardas: a máscara e a exibição de None valem para
        # qualquer linha — as ramificações abaixo não podem engoli-las
        self._marcar_troca_de_senha_sem_diff(registros)
        self._exibir_nulos_literalmente(registros)
        primeira = registros[-1]  # a mais antiga da página (ordem -history_date)
        if primeira.prev_record is not None:
            return
        if not self._e_criacao_de_fato(primeira):
            return
        vazia = type(primeira)(pk=-1)  # pk impossível: m2m do vazio = []
        delta = primeira.diff_against(
            vazia, foreign_keys_are_objs=foreign_keys_are_objs,
        )
        helper = self.get_historical_record_context_helper(request, primeira)
        primeira.history_delta_changes = (
            helper.context_for_delta_changes(delta)
        )
        self._exibir_nulos_literalmente([primeira])

    @staticmethod
    def _exibir_nulos_literalmente(registros):
        """None renderiza vazio no template — o operador lê 'vazio → X' e
        não entende. Toda mudança com ponta None exibe 'None' literal. O
        helper do pacote já devolve os valores como string: FK nula aparece
        como 'Deleted <modelo> (pk=None)' (str do DeletedObject) — vira
        'None' também."""
        for registro in registros:
            mudancas = getattr(registro, 'history_delta_changes', None)
            if not mudancas:
                continue
            for mudanca in mudancas:
                for ponta in ('old', 'new'):
                    valor = mudanca[ponta]
                    if valor is None or (
                        isinstance(valor, str) and valor.startswith('Deleted ')
                    ):
                        mudanca[ponta] = 'None'

    @staticmethod
    def _marcar_troca_de_senha_sem_diff(registros):
        """Troca de senha: o campo é excluído do snapshot, então o diff
        puro não mostra a senha — a linha mascarada é anexada sempre que o
        motivo é troca de senha, com ou sem outras mudanças na linha, sem
        expor valor nenhum e sem duplicar."""
        for registro in registros:
            if registro.history_change_reason != MOTIVO_TROCA_SENHA:
                continue
            mudancas = list(getattr(registro, 'history_delta_changes', None) or [])
            if any(campo['field'] == 'Senha' for campo in mudancas):
                continue
            mudancas.append({'field': 'Senha', 'old': '••••', 'new': '••••'})
            registro.history_delta_changes = mudancas

    def revert_disabled(self, request, obj=None):
        """Linha de troca de senha NÃO é restaurável: o snapshot não guarda
        senha — o botão não teria efeito sobre ela e a linha é só
        auditoria. O obj varia pelo chamador do pacote: na página da
        versão é o registro vivo RECONSTRUÍDO, marcado com o atributo
        especial que aponta para a linha histórica; na listagem é o
        registro vivo puro (sem linha ligada)."""
        historico = getattr(obj, SIMPLE_HISTORY_REVERSE_ATTR_NAME, None)
        if historico is not None and historico.history_change_reason == (
            MOTIVO_TROCA_SENHA
        ):
            return True
        return super().revert_disabled(request, obj)

    def _e_criacao_de_fato(self, primeira):
        """Criação de fato: o timestamp de criação do registro vivo
        (created_at do BaseModel; date_joined do User) coincide com a
        primeira linha, na tolerância. Sem timestamp de criação no modelo
        (Group), mantém o comportamento antigo."""
        registro = primeira.instance
        criado_em = (
            getattr(registro, 'created_at', None)
            or getattr(registro, 'date_joined', None)
        )
        if criado_em is None:
            return True
        diferenca = (primeira.history_date - criado_em).total_seconds()
        return abs(diferenca) <= self._TOLERANCIA_CRIACAO.total_seconds()

    def save_model(self, request, obj, form, change):
        obj._change_reason = self._motivo_da_mudanca(obj, form, change)
        if change and not obj.history.exists():
            # registro anterior ao histórico, na primeira edição pelo admin:
            # ANTES do save o estado antigo ainda está no banco — grava a
            # linha de criação retroativa com ele (a timeline completa
            # permite voltar ao estado inicial de verdade)
            self._registrar_estado_inicial(obj)
        super().save_model(request, obj, form, change)

    def _registrar_estado_inicial(self, obj):
        """Captura o estado atual do registro (que nasceu antes do sistema
        de histórico) como linha retroativa de criação, datada no created_at
        (ou date_joined do User). O estado inicial passa a existir de
        verdade: exibível com diff e restaurável. Campos M2M (grupos do
        usuário) não entram na retroativa — só campos concretos."""
        antigo = type(obj).objects.get(pk=obj.pk)
        historico = obj.history.model
        pular = {
            'history_id', 'history_date', 'history_user',
            'history_type', 'history_change_reason',
        }
        dados = {
            campo.name: getattr(antigo, campo.name)
            for campo in historico._meta.fields
            if campo.name not in pular
        }
        criado_em = (
            getattr(antigo, 'created_at', None)
            or getattr(antigo, 'date_joined', None)
        )
        historico.objects.create(
            history_date=criado_em or timezone.now(),
            history_type='+',
            history_change_reason='Estado inicial (registrado na primeira edição)',
            **dados,
        )

    @staticmethod
    def _motivo_da_mudanca(obj, form, change):
        """Sem entrada de operador: criação é 'Criado via admin'; edição
        lista os campos que o form alterou; save sem nenhuma alteração
        fica None."""
        if not change:
            return 'Criado via admin'
        if not form.changed_data:
            return None
        meta = type(obj)._meta
        rotulos = []
        for campo in form.changed_data:
            try:
                rotulos.append(str(meta.get_field(campo).verbose_name))
            except FieldDoesNotExist:
                rotulos.append(campo)
        return 'Alterado: ' + ', '.join(rotulos)
