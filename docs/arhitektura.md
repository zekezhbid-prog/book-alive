# Архитектура: Lorebook
Обновлено 24.12.2026. Последняя проверка: 10.12.2026, коммит d66a732 (экономная,
`docs/arhitektura-proverka-10122026.md`). Общие правила поведения - в `CLAUDE.md`, здесь не повторяются.

## Что делает проект
Веб-приложение: книга → главы, персонажи, места, сцены и промпты для картинок и видео; чат и
проверки по тексту. FastAPI + PostgreSQL, фронт на React.

## Модули
Пути от `backend/app/`.

| Модуль | Где | Что делает | Вход (контракт) | Данные, которыми владеет |
|---|---|---|---|---|
| Веб | `api/`, `main.py`, `image_output.py` | разбор запроса, ответ, коды ошибок | REST `/api` | Project, Illustration, ReviewRun |
| Вход в аккаунт | `auth.py`, `mail.py` | регистрация, сброс пароля, доступ | проверка на каждом запросе | User, PasswordReset |
| Импорт | `importing/` | файл → главы, без ИИ | `chapters`, `extract`, `private` | - |
| Версии книги | `services/versions.py` | коммиты и откат всей книги | функции модуля | ChapterRevision, BookVersion, VersionChapter |
| Анализ | `analysis/` | поиск персонажей и мест | `runner`, `entities`, `card`, `card_rules` | Entity, EntityFact, ChapterExtraction, AnalysisRun |
| Сцены | `scenes/` | сцены, эпизоды, видеопромпты, архив | `service`, `splitting`, `export`, `archive` | Scene, Episode, SceneSplit |
| Проверки | `review/` | проверки текста, бета-читатель | `service`, `beta` | BetaReview |
| Чат | `rag/` | индекс, поиск, ответы с цитатами | `index`, `chat`, `jobs` | Chunk, ChatThread, ChatMessage |
| Картинки | `images/`, `illustrations.py` | стиль, промпты, генерация | `generate`, `prompts`, `styles`, `store` | Image и файлы картинок |
| Модели ИИ | `llm/` | создание моделей, вызовы, расход | `registry`, `calls.TextModel` | UsageEvent |
| Основа | `models.py`, `db.py`, `config.py`, `crypto.py` | таблицы, сессии, настройки, ключи | - | Connection, AppSetting (пишут `api/connections`, `llm/provision`) |
| Фронт | `frontend/src/` | интерфейс | `api.ts` - единственный клиент сервера, `i18n.tsx` - все строки | - |

## Кто от кого может зависеть
`main → api → предметные модули → llm → models → db`. Только в эту сторону.
- Предметные модули не импортируют `api/` и не знают про FastAPI-маршруты.
- Файлы `api/` не импортируют друг друга. Границу проверяет `tests/test_architecture.py`.
- Анализ переносит картинки при объединении карточек через `images/store.move_to_card`. Общий формат HTTP-ответов галереи и сцен хранится в `image_output.py`.
- Для проекта допускается один активный поиск (`uq_analysis_runs_one_running`, миграция 0039). При глубоком поиске `analysis/deep` передаёт проверку отмены в `analysis/entities`. Облик и характер обрабатываются пакетами по свободным местам `llm/parallel`. Перед следующим пакетом сохраняются ответы и проверяется отмена в потоке владельца сессии.
- В окнах карточек, картинок, галереи и сцен `components/useDrawing.ts` проверяет стиль, подключение и модель через `api.settings`. Из одного ответа строятся подсказка `DrawNotice` и выбор модели `Composer → DrawModelSelect`. Выбор в диалоге действует только в нём. До подтверждения настроек рисование заблокировано.
- Из чужого модуля брать только имена без подчёркивания (план: сейчас нарушено).

## Запрещено
- Создавать текстовую модель или вызывать SDK провайдера вне `llm/`.
- Обращаться к модели мимо `TextModel` (иначе нет учёта расхода и защиты приватных глав).
- Писать в таблицу, у которой есть хозяин, в обход его модуля (новый код).
- Удалять картинки побочным эффектом другого действия.
- Новый внешний сервис вызывать из двух мест.

## Известные отступления
Найдены 10.12.2026, чинить позже (номера - из отчёта проверки).
2. `scenes/service.py` - несколько разных дел. План: разделить переносом, по куску (12.12.2026 вынесены архив в `archive.py` и разбиение на сцены и подсцены в `splitting.py`).
3. Чужие «приватные» функции в `scenes/export`, `illustrations`, `rag/chat`, `analysis/deep`. Петля пакетов `analysis ↔ scenes` (план: `norm` и `_mentions` в `names.py`).
4. Большие `Entities.tsx`, `Scenes.tsx`, `ReferenceChat.tsx`.
5. Типы API дублируются вручную в `api.ts`.
- Мелочи: `_project()` повторён в нескольких файлах `api/`; `images/generate.py` ходит к провайдеру своим `httpx`, мимо `llm/registry.py`; `Entity` пишет и `api/images.py` (импорт карточки), `ChapterExtraction` - и `review/continuity.py`, `Chapter` - `api/projects.py` и `services/versions.py`.
