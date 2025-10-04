from django import forms
from django.conf import settings

CKAN_PORTAL_CHOICES = [
    ('https://data.kr-rada.gov.ua', 'data.kr-rada.gov.ua - Кропивницька МР'),
    ('https://data.dniprorada.gov.ua', 'data.dniprorada.gov.ua - Дніпровська МР'),
    ('https://opendata.ternopilcity.gov.ua', 'opendata.ternopilcity.gov.ua - Тернопільська МР'),
    ('https://opendata.city-adm.lviv.ua', 'opendata.city-adm.lviv.ua - Львівська МР'),
    ('https://data.loda.gov.ua', 'data.loda.gov.ua - Львівська ОДА'),
    ('https://data.gov.ua/', 'data.gov.ua - Портал відкритих даних України'),
]

DEFAULT_CKAN_PORTAL = getattr(settings, 'CKAN_BASE_URL', '').rstrip('/') or CKAN_PORTAL_CHOICES[0][0]
if DEFAULT_CKAN_PORTAL not in {choice[0] for choice in CKAN_PORTAL_CHOICES}:
    DEFAULT_CKAN_PORTAL = CKAN_PORTAL_CHOICES[0][0]


class DatasetSearchForm(forms.Form):
    base_url = forms.ChoiceField(
        label='Портал CKAN',
        choices=CKAN_PORTAL_CHOICES,
        initial=DEFAULT_CKAN_PORTAL,
        help_text='Оберіть портал CKAN із переліку.',
    )
    query = forms.CharField(
        label='Пошуковий запит',
        required=False,
        help_text='Можна залишити порожнім, щоб отримати всі набори.',
    )
    rows = forms.IntegerField(
        label='Максимальна кількість наборів',
        min_value=1,
        max_value=1000,
        initial=100
    )
    api_key = forms.CharField(
        label='CKAN API ключ',
        required=False,
        help_text='Вкажіть ключ, якщо потрібен доступ до приватних наборів.',
        widget=forms.PasswordInput(render_value=True)
    )
    export_format = forms.ChoiceField(
        label='Формат експорту',
        choices=(('csv', 'CSV'), ('xlsx', 'Excel (XLSX)')),
        initial='csv'
    )
