﻿# CKAN Export Dashboard

Невеликий інструмент для перегляду пошукових результатів з CKAN та запуску експорту в CSV/XLSX із зручного інтерфейсу.

## Можливості
- Авторизація та персональний список останніх експортів.
- Пошук наборів даних на кількох муніципальних порталах CKAN.
- Черга експорту (Celery + Redis) з можливістю отримання XLSX/CSV.
- Моніторинг статусів з live-оновленням та можливістю видалити непотрібні експорти.
- Перемикання світлої/темної теми без перезавантаження сторінки.

## Швидкий старт
1. Створіть `.env` (або використайте змінні оточення) та задайте базові параметри:
   ```bash
   copy .env.example .env
   ```
2. Встановіть залежності та виконайте міграції:
   ```bash
   pip install -r requirements.txt
   python manage.py migrate
   ```
3. Запустіть сервер Django:
   ```bash
   python manage.py runserver
   ```
4. Окремо запустіть Celery worker (не забудьте про брокера повідомлень):
   ```bash
   celery -A ckan_portal worker -l info
   ```

## Тестування
```bash
python manage.py test dashboard
```

## Структура
- `dashboard/` – веб-інтерфейс, форми, celery-таски.
- `templates/` та `static/` – UI з сучасним дизайном та dark-mode.
- `media/exports/` – готові CSV/XLSX, назви файлів містять портал і timestamp.

## Docker швидкий старт
1. Скопіюйте `.env.example` у `.env` та за потреби оновіть параметри CKAN.
2. Зберіть та запустіть стек:
   ```bash
   docker compose up --build
   ```
3. В окремому терміналі виконайте міграції після запуску контейнерів:
   ```bash
   docker compose run --rm web python manage.py migrate
   ```
4. Інтерфейс Django буде доступний на http://localhost:8000, Celery worker автоматично підключений до Redis.

Docker Compose автоматично підіймає Redis та встановлює `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND`, тож додаткових налаштувань брокера не потрібно. Для зупинки використайте `docker compose down`.


