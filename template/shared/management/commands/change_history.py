"""Modifica o histórico do django-simple-history — todas as tabelas
geradas.

Descoberta: os modelos rastreados vêm do registro do próprio pacote
(`registered_models`) e de cada um sai o modelo histórico via
`.history.model`; as tabelas M2M do histórico (ex.: a composição de
grupos do User) são alcançadas pelas FKs `history` que apontam para um
modelo histórico — o pacote não as marca com HistoricalChanges.

Sem ``--remove`` é inventário: imprime a contagem por tabela e NADA é
apagado. Com ``--remove``, apaga as linhas de histórico de todas elas —
os registros vivos nunca são tocados.
"""

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db.models import ForeignKey
from simple_history.models import registered_models


class Command(BaseCommand):
    help = (
        'Apaga as linhas do histórico (django-simple-history). Sem '
        '--remove, mostra só o inventário; registros vivos nunca são tocados.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--remove',
            action='store_true',
            help='Apaga de fato; sem ela, o comando é só inventário.',
        )

    def _tabelas_historicas(self):
        # o registro também contém o through do M2M (User_groups), que não
        # tem manager de histórico — só os rastreados o têm
        rastreados = {
            modelo for modelo in registered_models.values()
            if hasattr(modelo, 'history')
        }
        historicos = {rastreado.history.model for rastreado in rastreados}
        todos = set(apps.get_models())
        # M2M do histórico (ex.: HistoricalUser_groups): FK 'history' para
        # um modelo histórico — o pacote não as marca como HistoricalChanges
        for historico in list(historicos):
            historicos |= {
                modelo for modelo in todos
                if any(
                    isinstance(campo, ForeignKey)
                    and campo.remote_field.model is historico
                    for campo in modelo._meta.fields
                )
            }
        return sorted(historicos, key=lambda modelo: modelo._meta.db_table)

    def handle(self, *args, **options):
        historicos = self._tabelas_historicas()
        total = 0
        for modelo in historicos:
            contagem = modelo.objects.count()
            total += contagem
            self.stdout.write(f'{modelo._meta.db_table}: {contagem} linha(s)')

        if not options['remove']:
            self.stdout.write(self.style.WARNING(
                f'Total: {total} linha(s). Sem --remove, nada foi apagado.'
            ))
            return

        for modelo in historicos:
            modelo.objects.all().delete()
        self.stdout.write(self.style.SUCCESS(
            f'Histórico apagado: {total} linha(s) em {len(historicos)} '
            'tabela(s). Registros vivos intactos.'
        ))
