from calendar import monthrange
from datetime import date, timedelta
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.conf import settings
from django.db import models
from django.utils import timezone
from .pc_components import MONITOR_RESOLUTIONS, validate_components

class Branding(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    mode = models.CharField('Apresentação', max_length=12, choices=[('icon_text', 'Ícone + texto'), ('logo', 'Logo')], default='icon_text')
    title = models.CharField('Texto da marca', max_length=40, default='NexoIT')
    subtitle = models.CharField('Subtítulo', max_length=80, default='Centro de operações', blank=True)
    icon = models.CharField('Ícone', max_length=12, choices=[('server', 'Servidor'), ('monitor', 'Monitor'), ('network', 'Rede'), ('shield', 'Segurança')], default='server')
    logo_data = models.BinaryField(blank=True, default=bytes)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(pk=1), name='single_branding_record')]

class InventorySector(models.Model):
    name = models.CharField('Nome', max_length=100, unique=True)
    active = models.BooleanField('Ativo', default=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(models.functions.Lower('name'), name='inventory_sector_name_ci'),
        ]

    def __str__(self):
        return self.name


class Person(models.Model):
    class CardColor(models.TextChoices):
        NONE = '', 'Sem marcação'
        RED = 'red', 'Vermelho — antigo'
        YELLOW = 'yellow', 'Amarelo — quase antigo'

    name = models.CharField('Nome', max_length=120)
    extension = models.CharField('Ramal', max_length=20, blank=True)
    email = models.EmailField('E-mail corporativo', blank=True)
    sector = models.ForeignKey(InventorySector, verbose_name='Setor', on_delete=models.PROTECT,
                               null=True, blank=True, related_name='people')
    card_color = models.CharField('Cor do card', max_length=6, choices=CardColor.choices,
                                  blank=True, default=CardColor.NONE, db_default='')
    notes = models.TextField('Observações', blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name', 'pk']

class Equipment(models.Model):
    COMPUTER_TYPES = [('desktop', 'Desktop'), ('notebook', 'Notebook')]
    KINDS = [('pc', 'PC completo'), ('cpu', 'Processador'), ('ram', 'Memória RAM'), ('gpu', 'Placa de vídeo'), ('ssd', 'SSD'), ('hd', 'HD'), ('mouse', 'Mouse'), ('keyboard', 'Teclado'), ('monitor', 'Monitor'),
        ('storage', 'Armazenamento'), ('motherboard', 'Placa-mãe'), ('psu', 'Fonte'), ('case', 'Gabinete'), ('cooler', 'Refrigeração'), ('other', 'Outro componente')]
    RESOLUTIONS = MONITOR_RESOLUTIONS
    MOVEMENT_STATES = [('assigned', 'Em uso'), ('stock', 'Em estoque'), ('maintenance', 'Em manutenção'), ('retired', 'Baixado'), ('discarded', 'Descartado')]
    STATES = [*MOVEMENT_STATES, ('disassembled', 'Desmontado')]
    FINAL_STATES = ('discarded', 'disassembled')
    person = models.ForeignKey(Person, on_delete=models.SET_NULL, null=True, blank=True, related_name='equipment')
    state = models.CharField('Situação', max_length=12, choices=STATES, default='assigned')
    kind = models.CharField('Tipo', max_length=12, choices=KINDS)
    computer_type = models.CharField('Tipo de computador', max_length=8, choices=COMPUTER_TYPES,
                                     blank=True, default='', db_default='')
    description = models.CharField('Modelo / capacidade', max_length=160)
    hostname = models.CharField('Hostname', max_length=120, blank=True)
    operating_system = models.CharField('Sistema operacional', max_length=160, blank=True)
    specifications = models.TextField('Componentes do PC', max_length=4000, blank=True,
        help_text='Informe um componente por linha: processador, memória, armazenamento, placa de vídeo e outros. Inclua capacidades e modelos.')
    components = models.JSONField('Peças do PC', default=list, blank=True, validators=[validate_components])
    quantity = models.PositiveSmallIntegerField('Quantidade', default=1)
    resolution = models.CharField('Resolução', max_length=20, choices=RESOLUTIONS, blank=True)
    asset_tag = models.CharField('Patrimônio / série', max_length=100, blank=True)
    serial_number = models.CharField('Número de série', max_length=100, blank=True)
    purchased_on = models.DateField('Data de compra', null=True, blank=True)
    unit_cost = models.DecimalField('Valor unitário (R$)', max_digits=12, decimal_places=2, null=True, blank=True)
    warranty_until = models.DateField('Garantia até', null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['kind', 'pk']
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gte=1), name='equipment_quantity_positive'), models.CheckConstraint(condition=models.Q(unit_cost__gte=0) | models.Q(unit_cost__isnull=True), name='equipment_cost_nonnegative'), models.CheckConstraint(condition=(models.Q(state='assigned', person__isnull=False) | models.Q(state__in=['stock', 'maintenance', 'retired', 'discarded', 'disassembled'], person__isnull=True)), name='equipment_location_matches_state')]

    @property
    def inventory_label(self):
        if self.kind == 'pc':
            return self.get_computer_type_display() if self.computer_type else 'Computador'
        return self.get_kind_display()

    @property
    def location(self):
        return self.person.name if self.person_id else self.get_state_display()

    @property
    def component_details(self):
        from .pc_components import CATALOG, cpu_clock_label
        resolutions = dict(MONITOR_RESOLUTIONS)
        return [dict(row, label=CATALOG[row['type']][0], resolution_label=resolutions.get(row.get('resolution'), ''),
                     clock_label=cpu_clock_label(row['model']) if row['type'] == 'cpu' else '')
                for row in self.components]

    @property
    def is_final(self):
        return self.state in self.FINAL_STATES

    @property
    def can_disassemble(self):
        return self.state == 'stock' and self.kind == 'pc' and self.quantity == 1 and bool(self.components)


class InventorySheetState(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    initialized = models.BooleanField(default=False)
    last_success = models.DateTimeField(null=True, blank=True)
    report = models.JSONField(default=list, blank=True)


class InventorySheetBinding(models.Model):
    equipment = models.OneToOneField(Equipment, on_delete=models.SET_NULL, null=True, related_name='sheet_binding')
    source = models.JSONField(default=list, blank=True)
    local_values = models.JSONField(default=list, blank=True)
    blocked = models.BooleanField(default=False)


class EquipmentMovement(models.Model):
    equipment = models.ForeignKey(Equipment, on_delete=models.SET_NULL, null=True, related_name='movements')
    description = models.CharField(max_length=260)
    quantity = models.PositiveSmallIntegerField()
    origin = models.CharField(max_length=160)
    destination = models.CharField(max_length=160)
    note = models.CharField('Observação', max_length=255, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

class Service(models.Model):
    RENEWAL_MONTHS = [(1, 'Mensal'), (3, 'Trimestral'), (6, 'Semestral'), (12, 'Anual'), (24, 'Bienal'), (36, 'Trienal')]
    active = models.BooleanField('Em uso', default=True)
    name = models.CharField('Serviço', max_length=120)
    provider = models.CharField('Fornecedor', max_length=120, blank=True)
    expires_on = models.DateField('Data de expiração')
    warn_days = models.PositiveSmallIntegerField('Avisar com antecedência (dias)', default=30)
    cost = models.DecimalField('Valor por renovação (R$)', max_digits=12, decimal_places=2, null=True, blank=True)
    renewal_months = models.PositiveSmallIntegerField('Periodicidade da renovação', choices=RENEWAL_MONTHS, null=True, blank=True,
        help_text='Não informada: não participa das estimativas mensais e anuais. O vencimento continua sendo atualizado manualmente.')
    notes = models.TextField('Observações', blank=True)

    class Meta:
        ordering = ['expires_on', 'name']
        constraints = [models.CheckConstraint(condition=models.Q(cost__gte=0) | models.Q(cost__isnull=True), name='service_cost_nonnegative'),
            models.CheckConstraint(condition=models.Q(renewal_months__in=[1, 3, 6, 12, 24, 36]) | models.Q(renewal_months__isnull=True), name='service_valid_renewal_months')]

    @property
    def days_left(self):
        return (self.expires_on - timezone.localdate()).days

    @property
    def status(self):
        if not self.active:
            return 'disabled'
        return 'expired' if self.days_left < 0 else 'warning' if self.days_left <= self.warn_days else 'healthy'

    @property
    def status_label(self):
        if not self.active:
            return 'Desabilitado'
        return 'Vencido' if self.days_left < 0 else 'Vence hoje' if self.days_left == 0 else f'{self.days_left} dias restantes'

class Routine(models.Model):
    PERIODS = [('daily', 'Diária'), ('weekly', 'Semanal'), ('monthly', 'Mensal'), ('annual', 'Anual')]
    title = models.CharField('Tarefa', max_length=160)
    frequency = models.CharField('Frequência', max_length=10, choices=PERIODS)
    description = models.TextField('Instruções', blank=True)
    active = models.BooleanField('Ativa', default=True)
    deleted_at = models.DateTimeField(null=True, editable=False)
    scheduled_on = models.DateField('Data de referência (opcional)', null=True, blank=True,
        help_text='Somente mensais e anuais. Deixe vazio para não definir data. Mensais repetem o dia; anuais repetem dia e mês. Se o dia não existir, vale o último dia do mês. O ano é apenas referência e os períodos de conclusão não mudam.')
    audit_started_on = models.DateField(default=timezone.localdate, editable=False)
    active_since = models.DateField(default=timezone.localdate, editable=False)
    generated_through = models.DateField(null=True, editable=False)

    class Meta:
        ordering = ['frequency', 'title']

    def clean(self):
        super().clean()
        if self.scheduled_on and self.frequency not in ('weekly', 'monthly', 'annual'):
            raise ValidationError({'scheduled_on': 'Rotinas diárias não usam data de referência.'})

    def scheduled_date_for(self, day=None):
        if not self.scheduled_on or self.frequency == 'daily':
            return None
        day = day or timezone.localdate()
        if self.frequency == 'weekly':
            return self.period_start(day) + timedelta(days=self.scheduled_on.weekday())
        month = day.month if self.frequency == 'monthly' else self.scheduled_on.month
        return date(day.year, month, min(self.scheduled_on.day, monthrange(day.year, month)[1]))

    @property
    def scheduled_date(self):
        return self.scheduled_date_for()

    def period_start(self, day=None):
        day = day or timezone.localdate()
        if self.frequency == 'weekly':
            return day - timedelta(days=day.weekday())
        if self.frequency == 'monthly':
            return day.replace(day=1)
        if self.frequency == 'annual':
            return day.replace(month=1, day=1)
        return day

class RoutineCompletion(models.Model):
    routine = models.ForeignKey(Routine, on_delete=models.PROTECT, related_name='completions')
    period_start = models.DateField()
    completed_at = models.DateTimeField(default=timezone.now)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title_snapshot = models.CharField(max_length=160)
    frequency_snapshot = models.CharField(max_length=10, choices=Routine.PERIODS)
    voided_at = models.DateTimeField(null=True, editable=False)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='routine_corrections', editable=False)

    class Meta:
        ordering = ['-completed_at']
        constraints = [models.UniqueConstraint(fields=['routine', 'period_start'], condition=models.Q(voided_at__isnull=True), name='one_valid_completion_per_period')]


class RoutinePeriod(models.Model):
    routine = models.ForeignKey(Routine, on_delete=models.PROTECT, related_name='periods')
    period_start = models.DateField()
    period_end = models.DateField()
    title_snapshot = models.CharField(max_length=160)
    frequency_snapshot = models.CharField(max_length=10, choices=Routine.PERIODS)
    description_snapshot = models.TextField(blank=True)
    completion = models.OneToOneField(RoutineCompletion, null=True, on_delete=models.PROTECT, related_name='audit_period')
    legacy_execution = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period_start', 'title_snapshot', '-pk']
        constraints = [models.UniqueConstraint(fields=['routine', 'period_start'], name='one_routine_audit_period')]

    @property
    def status(self):
        if self.completion_id:
            return 'done'
        if self.cancelled_at:
            return 'cancelled'
        return 'missed' if self.period_end < timezone.localdate() else 'pending'

    @property
    def status_label(self):
        return {'done':'Concluída', 'cancelled':'Cancelada', 'missed':'Não realizada', 'pending':'Pendente no período'}[self.status]

class Ticket(models.Model):
    external_id = models.PositiveIntegerField(unique=True)
    number = models.CharField(max_length=40)
    subject = models.CharField(max_length=255)
    requester = models.CharField(max_length=160)
    status = models.CharField(max_length=80)
    state = models.CharField(max_length=20)
    priority = models.CharField(max_length=80, blank=True)
    assigned_to = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    synced_at = models.DateTimeField(auto_now=True)
    sla_name = models.CharField(max_length=80, blank=True)
    sla_hours = models.PositiveSmallIntegerField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    remaining_work_seconds = models.IntegerField(null=True, blank=True)
    sla_computed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-updated_at']

    @property
    def sla_stale(self):
        return not self.sla_computed_at or timezone.now() - self.sla_computed_at > timedelta(minutes=3)

    @property
    def sla_status(self):
        if self.state != 'open':
            return 'closed'
        if not self.due_at or self.sla_stale or self.remaining_work_seconds is None:
            return 'unknown'
        if timezone.now() >= self.due_at:
            return 'overdue'
        return 'warning' if self.remaining_work_seconds <= 7200 else 'healthy'

    @property
    def sla_label(self):
        return {'closed': 'Encerrado', 'unknown': 'Sem confirmação', 'overdue': 'Atrasado', 'warning': 'Perto do prazo', 'healthy': 'No prazo'}[self.sla_status]

    @property
    def remaining_label(self):
        if self.remaining_work_seconds is None or self.sla_stale:
            return 'Aguardando cálculo'
        minutes = (abs(self.remaining_work_seconds) + 59) // 60
        return f'{minutes // 60}h {minutes % 60:02d}min'

    @property
    def elapsed_label(self):
        minutes = max(0, int(((self.closed_at or timezone.now()) - self.created_at).total_seconds()) // 60)
        return f'{minutes // 60}h {minutes % 60:02d}min'


class Improvement(models.Model):
    PRIORITIES = [('high', 'Alta'), ('medium', 'Média'), ('low', 'Baixa')]
    STATES = [('proposed', 'Proposta'), ('selected', 'Selecionada'), ('done', 'Concluída')]
    title = models.CharField('Melhoria', max_length=160)
    description = models.TextField('Descrição', blank=True)
    area = models.CharField('Área / serviço', max_length=100, blank=True)
    priority = models.CharField('Prioridade', max_length=10, choices=PRIORITIES, default='medium')
    state = models.CharField('Situação', max_length=10, choices=STATES, default='proposed')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['state', '-updated_at']


class ServiceMonitor(models.Model):
    external_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=160)
    status = models.CharField(max_length=12, default='unknown')
    checked_at = models.DateTimeField(null=True)
    latency_ms = models.FloatField(null=True)
    uptime_24h = models.FloatField(null=True)
    samples = models.JSONField(default=list)
    imported_at = models.DateTimeField(auto_now=True)

    @property
    def current_status(self):
        if not self.checked_at or timezone.now() - self.checked_at > timedelta(minutes=3):
            return 'unknown'
        return self.status

    @property
    def status_label(self):
        return {'up': 'Disponível', 'down': 'Indisponível', 'pending': 'Verificando', 'maintenance': 'Em manutenção'}.get(self.current_status, 'Sem informação')

    class Meta:
        ordering = ['name']

class SyncState(models.Model):
    key = models.CharField(max_length=40, unique=True)
    last_attempt = models.DateTimeField(null=True)
    last_success = models.DateTimeField(null=True)
    error = models.CharField(max_length=255, blank=True)

class QuickLink(models.Model):
    name = models.CharField('Nome', max_length=100)
    url = models.URLField('Endereço', max_length=500)
    category = models.CharField('Categoria', max_length=80, blank=True)
    description = models.CharField('Descrição', max_length=200, blank=True)
    icon = models.CharField('Ícone', max_length=12, choices=[('network', 'Rede / pfSense'), ('phone', 'Telefonia / PABX'), ('server', 'Servidor'), ('monitor', 'Sistema / TOTVS'), ('shield', 'Segurança'), ('external', 'Externo')], default='monitor')

    class Meta:
        ordering = ['category', 'name']

class KnowledgeArticle(models.Model):
    external_id = models.PositiveIntegerField(unique=True)
    title = models.CharField(max_length=255)
    category = models.CharField(max_length=160)
    body = models.TextField()
    public = models.BooleanField(default=True)
    updated_at = models.DateTimeField()

    class Meta:
        ordering = ['category', 'title']

class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=160)
    detail = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    failures = models.PositiveIntegerField(default=0)
    window_start = models.DateTimeField(default=timezone.now)
    kind = models.CharField(max_length=4, null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)


class ServerAccessSource(models.Model):
    name = models.CharField(max_length=64, unique=True)
    allowed_ip = models.GenericIPAddressField(null=True, blank=True)
    enabled = models.BooleanField(default=False)
    token_hash = models.CharField(max_length=64, blank=True, editable=False)
    last_seen_at = models.DateTimeField(null=True, editable=False)
    last_event_at = models.DateTimeField(null=True, editable=False)
    last_gap_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ['name']

    @property
    def online(self):
        return self.enabled and self.last_seen_at is not None and self.last_seen_at >= timezone.now() - timedelta(minutes=2)


class ServerAccessEvent(models.Model):
    source = models.ForeignKey(ServerAccessSource, on_delete=models.PROTECT, related_name='events')
    channel = models.CharField(max_length=8, choices=[('session', 'Sessões'), ('security', 'Segurança')])
    record_id = models.PositiveBigIntegerField()
    event_id = models.PositiveSmallIntegerField()
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    account = models.CharField(max_length=384, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    session_id = models.CharField(max_length=16, blank=True)
    logon_type = models.CharField(max_length=2, blank=True)
    failure_code = models.CharField(max_length=10, blank=True)
    notify = models.BooleanField(default=False, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'channel', 'record_id', 'occurred_at'], name='unique_windows_access_event')]
        indexes = [models.Index(fields=['-occurred_at', '-id'], name='access_event_time_idx')]

    @property
    def kind(self):
        return {21: 'logon', 23: 'logoff', 24: 'disconnect', 25: 'reconnect', 4625: 'failure'}[self.event_id]

    @property
    def label(self):
        return {21: 'Entrada', 23: 'Sessão encerrada', 24: 'Desconexão', 25: 'Reconexão', 4625: 'Falha de autenticação'}[self.event_id]

# NexoIT operational modules (no external service required).
class BackupJob(models.Model):
    name = models.CharField('Nome', max_length=120, unique=True)
    target = models.CharField('Sistema / dados protegidos', max_length=160)
    frequency_hours = models.PositiveSmallIntegerField('Intervalo esperado (horas)', default=24, validators=[MinValueValidator(1), MaxValueValidator(8760)])
    active = models.BooleanField('Ativo', default=True)
    auto_snapshot = models.BooleanField('Snapshot automático do banco NexoIT', default=False)
    last_attempt_at = models.DateTimeField(null=True, blank=True, editable=False)
    schedule_mode = models.CharField('Periodicidade', max_length=12, choices=[
        ('interval', 'Intervalo em horas (legado/manual)'), ('daily', 'Diário'),
        ('weekly', 'Semanal'), ('fortnightly', 'Quinzenal (14 dias)'), ('monthly', 'Mensal')],
        default='interval')
    schedule_time = models.TimeField('Horário', default='02:00')
    schedule_weekdays = models.JSONField('Dias da semana', default=list, blank=True)
    schedule_anchor = models.DateField('Primeira data quinzenal', null=True, blank=True)
    schedule_monthday = models.PositiveSmallIntegerField('Dia do mês', default=1, validators=[MinValueValidator(1), MaxValueValidator(31)])
    retention_days = models.PositiveSmallIntegerField('Retenção', choices=[(0,'Manter todas'), (30,'30 dias'), (60,'60 dias'), (90,'90 dias')], default=0)
    schedule_since = models.DateTimeField(null=True, blank=True, editable=False)
    run_requested_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['name']
        constraints = [models.CheckConstraint(condition=models.Q(frequency_hours__gte=1, frequency_hours__lte=8760), name='backup_interval_valid'),
            models.UniqueConstraint(fields=['auto_snapshot'], condition=models.Q(auto_snapshot=True, active=True), name='one_active_auto_snapshot')]


class BackupEvent(models.Model):
    job = models.ForeignKey(BackupJob, on_delete=models.PROTECT, related_name='events')
    kind = models.CharField('Tipo', max_length=12, choices=[('backup', 'Backup'), ('restore', 'Teste de restauração')])
    result = models.CharField('Resultado', max_length=8, choices=[('success', 'Sucesso'), ('failure', 'Falha')])
    source = models.CharField('Origem', max_length=8, choices=[('manual', 'Registro manual'), ('snapshot', 'Snapshot verificado'), ('copy','Cópia adicional')], default='manual', editable=False)
    occurred_at = models.DateTimeField('Data e hora')
    notes = models.CharField('Observações', max_length=500, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-occurred_at', '-pk']
        indexes = [models.Index(fields=['job', 'kind', '-occurred_at', '-id'], name='nexo_backup_latest')]
        constraints = [models.CheckConstraint(condition=models.Q(kind__in=['backup', 'restore'], result__in=['success', 'failure']), name='backup_result_valid')]


class NetworkAsset(models.Model):
    name = models.CharField('Nome', max_length=120)
    kind = models.CharField('Tipo', max_length=16, choices=[('server', 'Servidor'), ('router', 'Roteador'), ('switch', 'Switch'), ('printer', 'Impressora'), ('ap', 'Access point'), ('camera', 'Câmera'), ('other', 'Outro')])
    site = models.CharField('Unidade / local', max_length=120)
    address = models.GenericIPAddressField('Endereço IP', unpack_ipv4=True)
    vlan = models.PositiveSmallIntegerField('VLAN', null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(4094)])
    notes = models.CharField('Observações', max_length=500, blank=True)

    class Meta:
        ordering = ['site', 'name']
        constraints = [
            models.UniqueConstraint(fields=['site', 'address'], name='nexo_site_ip_unique'),
            models.CheckConstraint(condition=models.Q(vlan__isnull=True) | models.Q(vlan__gte=1, vlan__lte=4094), name='nexo_vlan_valid'),
        ]


class InventoryDevice(models.Model):
    name = models.CharField('Identificação do dispositivo', max_length=120, unique=True)
    token_hash = models.CharField(max_length=64, editable=False, unique=True)
    active = models.BooleanField(default=True)
    hardware = models.JSONField(default=dict, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['name']


class SoftwareLicense(models.Model):
    name = models.CharField('Produto / licença', max_length=160, unique=True)
    vendor = models.CharField('Fornecedor', max_length=120, blank=True)
    seats = models.PositiveIntegerField('Licenças adquiridas', validators=[MinValueValidator(1)])
    allocated = models.PositiveIntegerField('Licenças utilizadas', default=0)
    expires_on = models.DateField('Vencimento', null=True, blank=True)
    notes = models.CharField('Observações (sem chaves)', max_length=500, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [models.CheckConstraint(condition=models.Q(seats__gte=1), name='nexo_license_seats_positive')]

    @property
    def available(self):
        return self.seats - self.allocated


class AssetMaintenance(models.Model):
    equipment = models.ForeignKey(Equipment, on_delete=models.SET_NULL, null=True, related_name='maintenance_records', verbose_name='Equipamento')
    equipment_label = models.CharField(max_length=300, editable=False)
    warranty_until = models.DateField(null=True, blank=True, editable=False)
    title = models.CharField('Serviço ou manutenção', max_length=160)
    due_on = models.DateField('Data prevista')
    notes = models.CharField('Observações', max_length=500, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True, editable=False)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['due_on', 'pk']


class LocalArticle(models.Model):
    title = models.CharField('Título', max_length=255)
    category = models.CharField('Categoria', max_length=160)
    body = models.TextField('Conteúdo', max_length=30000)
    updated_at = models.DateTimeField(auto_now=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['category', 'title', 'pk']


class LifecycleCase(models.Model):
    kind = models.CharField('Processo', max_length=12, choices=[('onboarding', 'Admissão'), ('offboarding', 'Desligamento')])
    subject = models.CharField('Colaborador / referência', max_length=120)
    due_on = models.DateField('Data prevista')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['due_on', 'pk']


class LifecycleTask(models.Model):
    case = models.ForeignKey(LifecycleCase, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=160)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['pk']
        constraints = [models.UniqueConstraint(fields=['case', 'title'], name='nexo_case_task_unique')]


class MFAProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='nexo_mfa')
    encrypted_secret = models.TextField(editable=False)
    recovery_hashes = models.JSONField(default=list, editable=False)
    last_counter = models.BigIntegerField(default=-1, editable=False)
    version = models.CharField(max_length=64, editable=False)
    enabled_at = models.DateTimeField(auto_now_add=True)


class IntegrationToken(models.Model):
    name = models.CharField(max_length=100, unique=True)
    digest = models.CharField(max_length=64, unique=True, editable=False)
    active = models.BooleanField(default=True)
    scopes = models.JSONField(default=list)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)


class ConnectorConfig(models.Model):
    key = models.CharField(max_length=32, unique=True)
    encrypted = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)


class BackupArtifact(models.Model):
    """Inventário dos arquivos efetivamente gerados e verificados pelo NexoIT."""
    job = models.ForeignKey(BackupJob, on_delete=models.PROTECT, related_name='artifacts')
    filename = models.CharField(max_length=100, unique=True)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    local_deleted_at = models.DateTimeField(null=True, blank=True)


class BackupCopy(models.Model):
    """Uma cópia confirmada no destino identificado, não uma promessa de envio."""
    artifact = models.ForeignKey(BackupArtifact, on_delete=models.PROTECT, related_name='copies')
    destination_key = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    copied_at = models.DateTimeField()
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['artifact','destination_key'], name='unique_nexo_backup_copy')]
