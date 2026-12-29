from datetime import date
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm, SetPasswordForm
from django.db.models import Q
from .models import Person, InventorySector, Equipment, Improvement, Service, Routine
from .models import Branding
from .models import QuickLink
from urllib.parse import urlsplit
from .component_forms import ComponentsField
from .pc_components import legacy_suggestions
from .operating_systems import SYSTEMS

class QuickLinkForm(forms.ModelForm):
    class Meta:
        model = QuickLink
        fields = ['name', 'url', 'category', 'description', 'icon']

    def clean_url(self):
        value = self.cleaned_data['url']
        parsed = urlsplit(value)
        if parsed.scheme not in ['http', 'https'] or parsed.username or parsed.password:
            raise forms.ValidationError('Use HTTP ou HTTPS sem usuário ou senha no endereço.')
        return value
from io import BytesIO
from PIL import Image, UnidentifiedImageError

class BrandingForm(forms.ModelForm):
    logo = forms.FileField(label='Enviar logo', required=False, help_text='PNG, JPEG ou WebP. Até 1 MB e 2 milhões de pixels. A imagem será convertida para PNG.', widget=forms.FileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}))
    remove_logo = forms.BooleanField(label='Remover logo armazenada', required=False)

    class Meta:
        model = Branding
        fields = ['mode', 'title', 'subtitle', 'icon']

    def clean_logo(self):
        upload = self.cleaned_data.get('logo')
        if not upload:
            return None
        if upload.size > 1024 * 1024:
            raise forms.ValidationError('O arquivo deve ter no máximo 1 MB.')
        try:
            with Image.open(upload) as image:
                if image.format not in ['PNG', 'JPEG', 'WEBP'] or image.width * image.height > 2_000_000:
                    raise forms.ValidationError('Use PNG, JPEG ou WebP com até 2 milhões de pixels.')
                image.load()
                image.thumbnail((800, 400))
                output = BytesIO()
                image.convert('RGBA').save(output, format='PNG')
                return output.getvalue()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise forms.ValidationError('Imagem inválida ou muito grande.')

    def clean(self):
        data = super().clean()
        if data.get('logo') and data.get('remove_logo'):
            self.add_error('remove_logo', 'Escolha enviar ou remover a logo.')
        available = data.get('logo') or (self.instance.logo_data and not data.get('remove_logo'))
        if data.get('mode') == 'logo' and not available:
            self.add_error('logo', 'Envie uma logo para usar esta apresentação.')
        return data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.cleaned_data.get('logo'):
            instance.logo_data = self.cleaned_data['logo']
        elif self.cleaned_data.get('remove_logo'):
            instance.logo_data = b''
        if commit:
            instance.save()
        return instance

class PersonForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = ['name', 'extension', 'email', 'sector', 'card_color', 'notes']
        widgets = {'notes': forms.Textarea(attrs={'rows': 2}), 'card_color': forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['sector'].queryset = InventorySector.objects.filter(
            Q(active=True) | Q(pk=self.instance.sector_id)
        )
        self.fields['card_color'].choices = [
            (Person.CardColor.NONE, 'Sem marcação'),
            (Person.CardColor.RED, 'Vermelho'),
            (Person.CardColor.YELLOW, 'Amarelo'),
        ]

    def clean_card_color(self):
        if self.add_prefix('card_color') not in self.data:
            return self.instance.card_color
        return self.cleaned_data['card_color']


class InventorySectorForm(forms.ModelForm):
    class Meta:
        model = InventorySector
        fields = ['name', 'active']

class EquipmentForm(forms.ModelForm):
    components = ComponentsField(label='Peças do PC', required=False)
    operating_system = forms.ChoiceField(label='Sistema operacional', required=False)
    require_pc_components = True

    class Meta:
        model = Equipment
        fields = ['kind', 'computer_type', 'description', 'hostname', 'operating_system', 'components', 'quantity', 'resolution', 'asset_tag', 'purchased_on', 'warranty_until']
        widgets = {name: forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}) for name in ['purchased_on', 'warranty_until']}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.suggested_components = False
        self.fields['asset_tag'].label = 'Patrimônio / número de série'
        self.fields['kind'].choices = [(key, 'Computador' if key == 'pc' else label)
                                       for key, label in self.fields['kind'].choices]
        if self.instance.serial_number and not self.instance.asset_tag:
            self.fields['asset_tag'].widget.attrs['placeholder'] = self.instance.serial_number
        systems = [('', 'Selecione o sistema operacional'), *((name, name) for name in SYSTEMS)]
        current = self.instance.operating_system
        if current and current not in SYSTEMS:
            systems.append((current, current))
        self.fields['operating_system'].choices = systems
        if not self.is_bound and self.instance.kind == 'pc' and self.instance.specifications and not self.instance.components:
            suggested = legacy_suggestions(self.instance.specifications)
            self.initial['components'] = suggested
            self.suggested_components = bool(suggested)

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get('DELETE'):
            return data
        if data.get('kind') == 'pc':
            for field in ('hostname', 'operating_system', 'computer_type'):
                if self.add_prefix(field) not in self.data:
                    data[field] = getattr(self.instance, field)
            if self.add_prefix('components_present') not in self.data:
                self.add_error(None, 'O formulário foi atualizado. Reabra o cadastro antes de salvar as peças.')
            elif self.require_pc_components and not data.get('components') and not self.instance.specifications:
                self.add_error('components', 'Adicione pelo menos uma peça ao PC completo.')
            if data.get('quantity') != 1:
                self.add_error('quantity', 'Cadastre um PC por registro para identificar seu patrimônio e configuração.')
        elif data.get('components') or (self.instance.kind == 'pc' and self.instance.specifications):
            self.add_error('kind', 'Este registro tem uma configuração de PC. Mantenha o tipo PC completo para preservar os componentes.')
        if data.get('quantity', 1) < 1:
            self.add_error('quantity', 'Informe uma quantidade maior que zero.')
        if data.get('kind') == 'monitor' and not data.get('resolution'):
            self.add_error('resolution', 'Selecione a resolução do monitor.')
        if data.get('kind') != 'pc':
            data['computer_type'] = ''
            data['hostname'] = ''
            data['operating_system'] = ''
        if data.get('kind') != 'monitor':
            data['resolution'] = ''
        return data

class InventoryEquipmentForm(EquipmentForm):
    require_pc_components = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['description'].required = False
        if self.instance.pk:
            self.fields['kind'].disabled = True
            self.fields['kind'].widget.attrs['data-fixed-kind'] = ''
            if self.instance.kind != 'pc':
                self.fields.pop('computer_type')
        else:
            self.initial['kind'] = 'pc'
            self.instance.kind = 'pc'
            self.fields['kind'].disabled = True
            self.fields['kind'].widget = forms.HiddenInput()
            self.fields['quantity'].initial = 1
        if self.instance.kind == 'pc':
            self.fields['kind'].widget = forms.HiddenInput()
            self.fields['quantity'].widget = forms.HiddenInput()
            self.fields['quantity'].disabled = True
            self.fields['computer_type'].required = not self.instance.pk

    def clean_description(self):
        description = self.cleaned_data['description']
        if description:
            return description
        if self.cleaned_data.get('kind') == 'pc':
            return 'Computador sem modelo informado'
        raise forms.ValidationError('Informe o modelo ou a capacidade do equipamento.')


class StockEquipmentForm(EquipmentForm):
    class Meta(EquipmentForm.Meta):
        fields = EquipmentForm.Meta.fields + ['state']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['state'].choices = [(key, label) for key, label in Equipment.MOVEMENT_STATES if key not in ('assigned', 'discarded')]


class EquipmentMoveForm(forms.Form):
    quantity = forms.IntegerField(label='Quantidade a movimentar', min_value=1)
    state = forms.ChoiceField(label='Destino', choices=Equipment.MOVEMENT_STATES)
    person = forms.ModelChoiceField(label='Colaborador (para itens em uso)', queryset=Person.objects.all(), required=False)
    note = forms.CharField(label='Motivo / observação', max_length=255, required=False, help_text='O motivo é obrigatório para descarte.')
    revision = forms.CharField(widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        if data.get('state') == 'assigned' and not data.get('person'):
            self.add_error('person', 'Selecione o colaborador.')
        if data.get('state') != 'assigned' and data.get('person'):
            self.add_error('person', 'Colaborador só se aplica ao destino Em uso.')
        if data.get('state') == 'discarded' and not data.get('note'):
            self.add_error('note', 'Informe o motivo do descarte, como defeito ou fim de vida útil.')
        return data


class ImprovementForm(forms.ModelForm):
    class Meta:
        model = Improvement
        fields = ['title', 'description', 'area', 'priority', 'state']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ['name', 'provider', 'expires_on', 'warn_days', 'cost', 'renewal_months', 'notes']
        widgets = {'expires_on': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}), 'notes': forms.Textarea(attrs={'rows': 3})}

class DateRangeForm(forms.Form):
    start = forms.DateField(label='De', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    end = forms.DateField(label='Até', required=False, widget=forms.DateInput(attrs={'type': 'date'}))

    def clean(self):
        data = super().clean()
        start, end = data.get('start'), data.get('end')
        if start and end and start > end:
            raise forms.ValidationError('A data inicial deve ser anterior ou igual à final.')
        if start and end and (end - start).days > 365:
            raise forms.ValidationError('Consulte no máximo 366 dias por vez.')
        return data


class RoutineForm(forms.ModelForm):
    scheduled_weekday = forms.TypedChoiceField(label='Dia da semana (opcional)', required=False, coerce=int, empty_value=None,
        choices=[('', 'Sem dia definido'), (0, 'Segunda-feira'), (1, 'Terça-feira'), (2, 'Quarta-feira'),
                 (3, 'Quinta-feira'), (4, 'Sexta-feira'), (5, 'Sábado'), (6, 'Domingo')])
    scheduled_day = forms.IntegerField(label='Dia do mês (opcional)', required=False, min_value=1, max_value=31,
        help_text='Deixe vazio para não definir dia. Se o dia não existir no mês, vale o último dia.')
    scheduled_month = forms.TypedChoiceField(label='Mês (somente para rotina anual)', required=False, coerce=int, empty_value=None,
        choices=[('', 'Sem mês definido'), (1, 'Janeiro'), (2, 'Fevereiro'), (3, 'Março'), (4, 'Abril'),
                 (5, 'Maio'), (6, 'Junho'), (7, 'Julho'), (8, 'Agosto'), (9, 'Setembro'),
                 (10, 'Outubro'), (11, 'Novembro'), (12, 'Dezembro')],
        help_text='Na rotina anual, informe dia e mês ou deixe ambos vazios.')

    class Meta:
        model = Routine
        fields = ['title', 'frequency', 'scheduled_weekday', 'scheduled_day', 'scheduled_month', 'description', 'active']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.scheduled_on:
            if self.instance.frequency == 'weekly':
                self.initial['scheduled_weekday'] = self.instance.scheduled_on.weekday()
            else:
                self.initial['scheduled_day'] = self.instance.scheduled_on.day
            if self.instance.frequency == 'annual':
                self.initial['scheduled_month'] = self.instance.scheduled_on.month

    def clean(self):
        data = super().clean()
        frequency = data.get('frequency')
        weekday = data.get('scheduled_weekday')
        day, month = data.get('scheduled_day'), data.get('scheduled_month')
        self.instance.scheduled_on = None
        if weekday is not None:
            if frequency == 'weekly':
                self.instance.scheduled_on = date.fromisocalendar(2000, 1, weekday + 1)
            else:
                self.add_error('scheduled_weekday', 'O dia da semana é disponível somente para rotinas semanais.')
        if frequency not in ('monthly', 'annual'):
            if day is not None or month is not None:
                self.add_error('scheduled_day', 'Dia e mês são disponíveis somente para rotinas mensais e anuais.')
            return data
        if frequency == 'monthly' and month is not None:
            self.add_error('scheduled_month', 'A rotina mensal usa somente o dia do mês.')
        if frequency == 'annual' and (day is None) != (month is None):
            self.add_error('scheduled_day' if day is None else 'scheduled_month', 'Informe dia e mês ou deixe ambos vazios.')
        if day is not None and (frequency == 'monthly' or month is not None):
            try:
                # Leap-year anchor stores recurring day/month; no year is requested from the user.
                self.instance.scheduled_on = date(2000, month if frequency == 'annual' else 1, day)
            except ValueError:
                self.add_error('scheduled_day', 'Esse dia não existe no mês escolhido.')
        return data


class TechnicianCreateForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ['username', 'first_name', 'last_name', 'email']

class TechnicianEditForm(forms.ModelForm):
    class Meta:
        model = get_user_model()
        fields = ['first_name', 'last_name', 'email', 'is_active']
        labels = {'is_active': 'Conta ativa'}

class OptionalSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = False

    def clean(self):
        if not self.data.get('new_password1') and not self.data.get('new_password2'):
            self.cleaned_data['new_password1'] = ''
            self.cleaned_data['new_password2'] = ''
            return self.cleaned_data
        return super().clean()
