import csv
import io
import logging
import time
from typing import Callable, Dict, Iterable, List, Sequence, Tuple

import requests
from django.conf import settings
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)
RETRYABLE_STATUS_CODES = {502, 503, 504}


class CKANExportError(Exception):
    """Raised when CKAN responds with an error or unexpected payload."""


DATASET_HEADERS = [
    'Назва',
    'Назва_latun',
    'url_id',
    'Опис набору',
    'Теги',
    'Групи',
    'відповідальна особа',
    'Електронна адреса відповідальної особи',
    'Розпорядник',
    'Дата створення',
    'Дата оновлення',
    'Підстава та призначення збору інформації',
    'Частота оновлення',
    'Кількість ресурсів',
    'Формати',
    'edrpou',
]

RESOURCE_HEADERS = [
    'Назва ресурсу',
    'id набору',
    'id ресурсу',
    'url',
    'Створено',
    'Модифіковано',
    'Чи є датастор',
    'Формат',
    'Розмір',
]


def get_timeout() -> Tuple[int, int]:
    return getattr(settings, 'CKAN_REQUEST_TIMEOUT', (5, 60))


def get_retries() -> int:
    return getattr(settings, 'CKAN_REQUEST_RETRIES', 1)


def get_retry_backoff() -> float:
    return getattr(settings, 'CKAN_RETRY_BACKOFF_SECONDS', 1)


def request_ckan(url: str, params: Dict[str, str], headers: Dict[str, str]) -> requests.Response:
    timeout = get_timeout()
    retries = max(0, int(get_retries()))
    last_exc = None
    last_response = None

    for attempt in range(retries + 1):
        try:
            response = requests.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
            if response.status_code not in RETRYABLE_STATUS_CODES:
                return response
            last_response = response
            if attempt >= retries:
                raise CKANExportError(
                    f'CKAN портал тимчасово недоступний або не встиг обробити запит '
                    f'(HTTP {response.status_code}). Спробуйте ще раз, зменште кількість '
                    f'наборів на сторінку або повторіть експорт пізніше.'
                )
        except requests.Timeout as exc:
            last_exc = exc
            if attempt >= retries:
                _, read_timeout = timeout
                raise CKANExportError(
                    'CKAN портал не відповів у відведений час. '
                    f'Спробуйте ще раз, зменште кількість наборів або збільште CKAN_READ_TIMEOUT '
                    f'(зараз {read_timeout} с).'
                ) from exc
        except requests.RequestException as exc:
            last_exc = exc
            if attempt >= retries:
                raise CKANExportError(f'Помилка під час звернення до CKAN: {exc}') from exc

        backoff = float(get_retry_backoff())
        if last_response is not None:
            logger.warning(
                "Retrying CKAN request after HTTP %s: url=%s params=%s attempt=%s/%s",
                last_response.status_code,
                url,
                params,
                attempt + 1,
                retries + 1,
            )
            last_response = None
        if backoff > 0:
            time.sleep(backoff * (attempt + 1))

    raise CKANExportError(f'Помилка під час звернення до CKAN: {last_exc}')


def fetch_dataset_page(base_url: str, params: Dict[str, str], headers: Dict[str, str]) -> Tuple[List[dict], int, str]:
    response = request_ckan(
        f'{base_url}/api/3/action/package_search',
        params=params,
        headers=headers,
    )

    if response.status_code == 403:
        raise CKANExportError('Отримано відповідь 403 Forbidden. Перевірте права доступу або API ключ.')

    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise CKANExportError(f'HTTP-помилка CKAN: {exc}') from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise CKANExportError('Не вдалося розпарсити JSON-відповідь від CKAN.') from exc

    if not payload.get('success'):
        raise CKANExportError(payload.get('error', 'CKAN request was not successful.'))

    result = payload.get('result', {})
    datasets = result.get('results', []) or []
    total = result.get('count', len(datasets))
    return datasets, total, response.url



def collect_all_datasets(
    base_url: str,
    headers: Dict[str, str],
    params: Dict[str, str],
    total: int | None,
    progress_callback: Callable[[str, int, int | None, int | None], None] | None = None,
) -> Tuple[List[dict], int]:
    logger.info("Fetching CKAN datasets: base_url=%s q=%s rows=%s", base_url, params.get('q'), params.get('rows'))
    if progress_callback:
        progress_callback('fetching', 0, total, 0)
    datasets, total_first, _ = fetch_dataset_page(base_url, params, headers)
    if not total:
        total = total_first
    collected = list(datasets)
    page_size = int(params.get('rows') or len(collected) or 100)
    logger.info("Fetched CKAN datasets page: base_url=%s collected=%s total=%s", base_url, len(collected), total)
    if progress_callback:
        progress_callback('fetched', len(collected), total, None)

    start = len(collected)
    while start < total:
        page_params = dict(params)
        page_params['start'] = start
        logger.info("Fetching CKAN datasets page: base_url=%s start=%s rows=%s total=%s", base_url, start, page_size, total)
        if progress_callback:
            progress_callback('fetching', len(collected), total, start)
        page_datasets, _, _ = fetch_dataset_page(base_url, page_params, headers)
        if not page_datasets:
            logger.info("Stopping CKAN dataset collection: base_url=%s start=%s empty_page=true", base_url, start)
            break
        collected.extend(page_datasets)
        logger.info("Fetched CKAN datasets page: base_url=%s collected=%s total=%s", base_url, len(collected), total)
        if progress_callback:
            progress_callback('fetched', len(collected), total, None)
        if len(page_datasets) < page_size:
            break
        start = len(collected)

    return collected[:total], total

def fetch_edrpou_lookup(
    base_url: str,
    headers: Dict[str, str],
    datasets: Sequence[dict],
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> Dict[str, str]:
    """Collect edrpou codes for organizations referenced in datasets."""
    lookup: Dict[str, str] = {}
    organizations: Dict[str, dict] = {}
    for dataset in datasets:
        organization = dataset.get('organization') or {}
        org_id = organization.get('name') or organization.get('id')
        if org_id and org_id not in organizations:
            organizations[org_id] = organization

    timeout = get_timeout()
    total = len(organizations)
    logger.info("Fetching CKAN organization edrpou lookup: base_url=%s organizations=%s datasets=%s", base_url, total, len(datasets))

    for index, (org_id, organization) in enumerate(organizations.items(), start=1):
        if progress_callback:
            progress_callback(index, total, org_id)

        edrpou = organization.get('edrpou')
        extras = _to_map(organization.get('extras'))
        if not edrpou:
            edrpou = extras.get('edrpou')
        if edrpou:
            lookup[org_id] = edrpou
            title = organization.get('title')
            if title:
                lookup[title.lower()] = edrpou
            continue

        try:
            response = requests.get(
                f'{base_url}/api/3/action/organization_show',
                params={'id': org_id},
                headers=headers,
                timeout=timeout,
            )
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError):
            continue

        if not data.get('success'):
            continue

        result = data.get('result', {})
        edrpou = result.get('edrpou')
        extras = _to_map(result.get('extras'))
        if not edrpou:
            edrpou = extras.get('edrpou')

        if edrpou:
            lookup[org_id] = edrpou
            title = result.get('title')
            if title:
                lookup[title.lower()] = edrpou

    logger.info("Fetched CKAN organization edrpou lookup: base_url=%s organizations=%s matched=%s", base_url, total, len(lookup))
    return lookup


def _to_map(raw) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key:
                mapping[str(key).lower()] = value
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                key = item.get('key')
                if key:
                    mapping[str(key).lower()] = item.get('value', '')
    return mapping


def _coalesce(*values):
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            cleaned = value.strip()
            if cleaned:
                return cleaned
        elif value:
            return value
    return ''


def _formats_from_resources(resources: Iterable[dict]) -> str:
    seen: List[str] = []
    lookup = set()
    for resource in resources or []:
        if not isinstance(resource, dict):
            continue
        candidate = (resource.get('format') or resource.get('mimetype') or resource.get('resource_type') or '').strip()
        if not candidate:
            continue
        key = candidate.upper()
        if key not in lookup:
            lookup.add(key)
            seen.append(key)
    return ', '.join(seen)


def build_dataset_rows(datasets: Sequence[dict], base_url: str, edrpou_lookup: Dict[str, str] | None = None) -> List[List[str]]:
    rows: List[List[str]] = []
    edrpou_lookup = edrpou_lookup or {}
    for dataset in datasets:
        organization = dataset.get('organization') or {}
        extras = _to_map(dataset.get('extras'))
        org_extras = _to_map(organization.get('extras'))

        tags = []
        for tag in dataset.get('tags') or []:
            label = tag.get('name') if isinstance(tag, dict) else str(tag)
            if label:
                tags.append(label)
        tags_value = ', '.join(tags)

        groups = []
        for group in dataset.get('groups') or []:
            group_label = group.get('title') if isinstance(group, dict) else str(group)
            if group_label:
                groups.append(group_label)
        groups_value = ', '.join(groups)

        resources = dataset.get('resources') or []
        formats_value = _formats_from_resources(resources)

        purpose_value = _coalesce(
            dataset.get('purpose_of_collecting_information'),
            extras.get('purpose_of_collecting_information'),
            extras.get('pidstava_ta_pryznachennia_zboru_informatsii'),
            extras.get('pidstava_ta_pryznachennia_zboru_informacii'),
            extras.get('pidstava_ta_pryznachennia_zboru'),
            extras.get('pidstava'),
            extras.get('purpose_collecting_information'),
            extras.get('purpose'),
        )

        frequency_value = _coalesce(
            dataset.get('update_frequency'),
            dataset.get('frequency'),
            dataset.get('data_update_frequency'),
            extras.get('update_frequency'),
            extras.get('frequency'),
            extras.get('periodichnist_onovlennia'),
            extras.get('periodichnist_onovlennya'),
            extras.get('periodicity'),
            extras.get('update_period'),
        )

        maintainer_value = _coalesce(
            dataset.get('maintainer'),
            extras.get('vidpovidalna_osoba'),
            extras.get('vidpovidalna_osoba_pib'),
            dataset.get('author'),
            extras.get('author'),
        )

        maintainer_email = _coalesce(
            dataset.get('maintainer_email'),
            extras.get('vidpovidalna_osoba_email'),
            extras.get('maintainer_email'),
            dataset.get('author_email'),
            extras.get('author_email'),
        )

        owner_value = _coalesce(
            organization.get('title'),
            organization.get('name'),
            extras.get('rozporiadnyk'),
            org_extras.get('rozporiadnyk'),
            dataset.get('owner_org'),
        )

        edrpou_value = _coalesce(
            organization.get('edrpou'),
            org_extras.get('edrpou'),
            extras.get('edrpou'),
        )
        if not edrpou_value:
            org_slug = organization.get('name') or organization.get('id')
            org_title = organization.get('title')
            if org_slug:
                edrpou_value = edrpou_lookup.get(org_slug)
            if not edrpou_value and org_title:
                edrpou_value = edrpou_lookup.get(org_title.lower())

        dataset_id = dataset.get('id')
        dataset_url = f"{base_url}/dataset/{dataset_id}" if dataset_id else ''

        rows.append([
            _coalesce(dataset.get('title'), dataset.get('name')),
            dataset.get('name'),
            dataset_url,
            _coalesce(dataset.get('notes')),
            tags_value,
            groups_value,
            maintainer_value,
            maintainer_email,
            owner_value,
            dataset.get('metadata_created'),
            dataset.get('metadata_modified'),
            purpose_value,
            frequency_value,
            dataset.get('num_resources'),
            formats_value,
            edrpou_value,
        ])
    return rows


def build_resources_rows(datasets: Sequence[dict], base_url: str) -> List[List[str]]:
    rows: List[List[str]] = []
    for dataset in datasets:
        package_id = dataset.get('id')
        resources = dataset.get('resources') or []
        for resource in resources:
            if not isinstance(resource, dict):
                continue
            resource_id = resource.get('id')
            resource_package_id = resource.get('package_id') or package_id
            if resource_package_id and resource_id:
                resource_url = f"{base_url}/dataset/{resource_package_id}/resource/{resource_id}"
            else:
                resource_url = resource.get('url') or ''

            rows.append([
                resource.get('name'),
                resource_package_id,
                resource_id,
                resource_url,
                resource.get('created'),
                resource.get('last_modified'),
                resource.get('datastore_active'),
                resource.get('format'),
                resource.get('size'),
            ])
    return rows


def render_csv(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(['' if value is None else value for value in row])
    data = output.getvalue()
    return '﻿'.encode('utf-8') + data.encode('utf-8')


def build_dataset_csv(datasets: Sequence[dict], base_url: str, edrpou_lookup: Dict[str, str] | None = None) -> bytes:
    return render_csv(DATASET_HEADERS, build_dataset_rows(datasets, base_url, edrpou_lookup))


def build_resources_csv(datasets: Sequence[dict], base_url: str) -> bytes:
    return render_csv(RESOURCE_HEADERS, build_resources_rows(datasets, base_url))




def render_xlsx(headers: Sequence[str], rows: Sequence[Sequence[str]], sheet_name: str) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name
    worksheet.append(list(headers))
    for row in rows:
        worksheet.append(['' if value is None else value for value in row])

    for index in range(len(headers)):
        column_letter = get_column_letter(index + 1)
        max_length = len(str(headers[index])) if headers[index] is not None else 0
        for row in rows:
            if index < len(row) and row[index] is not None:
                cell_length = len(str(row[index]))
                if cell_length > max_length:
                    max_length = cell_length
        worksheet.column_dimensions[column_letter].width = min(max_length + 2, 60)

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_dataset_xlsx(datasets: Sequence[dict], base_url: str, edrpou_lookup: Dict[str, str] | None = None) -> bytes:
    rows = build_dataset_rows(datasets, base_url, edrpou_lookup)
    return render_xlsx(DATASET_HEADERS, rows, 'Datasets')


def build_resources_xlsx(datasets: Sequence[dict], base_url: str) -> bytes:
    rows = build_resources_rows(datasets, base_url)
    return render_xlsx(RESOURCE_HEADERS, rows, 'Resources')
