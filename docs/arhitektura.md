# Архитектура: Lorebook
Обновлено 24.12.2026. Последняя проверка: 24.12.2026, коммит f8655de
(`docs/arhitektura-proverka-24122026.md`). Общие правила поведения - в `CLAUDE.md`, здесь не повторяются.

## Что делает проект
Веб-приложение: книга → главы, персонажи, места, сцены и промпты для картинок и видео; чат и
проверки по тексту. FastAPI + PostgreSQL, фронт на React.

## Модули
Пути от `backend/app/`.

| Модуль | Где | Что делает | Вход (контракт) | Данные, которыми владеет |
|---|---|---|---|---|
| Веб | `api/`, `main.py`, `image_output.py`, `slowlog.py` | разбор запроса, ответ, коды ошибок; журнал медленных запросов с состоянием пула | REST `/api` | Project, Illustration, ReviewRun |
| Голос | `voice.py`, `api/voice.py` | речь → текст локальной моделью Whisper | `transcribe` | файлы модели в `data/whisper` |
| Вход в аккаунт | `auth.py`, `mail.py` | регистрация, сброс пароля, доступ | проверка на каждом запросе | User, PasswordReset |
| Импорт | `importing/` | файл → главы, без ИИ | `chapters`, `extract`, `private` | - |
| Версии книги | `services/versions.py` | коммиты и откат всей книги | функции модуля | ChapterRevision, BookVersion, VersionChapter |
| Анализ | `analysis/` | поиск персонажей и мест | `runner`, `entities`, `card`, `card_rules` | Entity, EntityFact, ChapterExtraction, AnalysisRun |
| Сцены | `scenes/` | сцены, эпизоды, видеопромпты, архив | `service`, `splitting`, `export`, `archive` | Scene, Episode, SceneSplit |
| Проверки | `review/` | проверки текста, бета-читатель, статистика, типографика | `service`, `beta`, `continuity`, `stats`, `typography` | BetaReview |
| Чат | `rag/` | локальные эмбеддинги, индекс, поиск, агент LangGraph, ответы с цитатами | `index`, `chat`, `jobs` | Chunk, ChatThread, ChatMessage |
| Картинки | `images/`, `illustrations.py` | стиль, ракурсы, промпты, генерация, проверка стиля, разбор референсов | `generate`, `prompts`, `styles`, `store`, `angles` | Image и файлы картинок |
| Модели ИИ | `llm/` | создание моделей, вызовы, расход, модель на задачу, параллельные пакеты | `registry`, `calls.TextModel`, `prefs`, `parallel` | UsageEvent |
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
3. Внутренние имена соседних файлов в `scenes/export`, `rag/chat`, `analysis/deep` (`illustrations` исправлен). Петля пакетов `analysis ↔ scenes`: `analysis/entities` → `scenes/cards`, `scenes/service` → `analysis/entities.norm` (план: общий `names.py`, LOR-9).
4. Большие `Entities.tsx`, `Scenes.tsx`, `ReferenceChat.tsx`.
5. Типы API дублируются вручную в `api.ts`.
- Найдены 24.12.2026: проверка подключения (`api/connections.py`) зовёт модель мимо `TextModel`, вызов не попадает в журнал расхода; `api/scenes.py`, `api/images.py`, `api/analysis.py` по 800-1000 строк, предметная работа в маршрутах.
- Мелочи: `_project()` повторён в нескольких файлах `api/`; `images/generate.py` ходит к провайдеру своим `httpx`, мимо `llm/registry.py`, и сам пишет `UsageEvent`; `Entity` пишет и `api/images.py` (импорт карточки и пустая карточка), `ChapterExtraction` - и `review/continuity.py`, `Chapter` - `api/projects.py` и `services/versions.py`.
