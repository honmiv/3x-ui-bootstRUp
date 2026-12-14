# Рефакторинг 3x-UI BootstRUp: большой план

> Статус: в процессе. **Фазы A и B + C1 + C3 + C4 + C5 + D1 + E1 + F1 выполнены** (A — защитный слой unit-тестов и фиксация контрактов; B — шаблонизация `sub-server/server.py`; C1 — maintenance-срез `ssh_deployer.py` → `deployers/maintenance.py`; C3 — deploy-ветки → `deployers/panel_deployer.py` + `deployers/sub_deployer.py`; C4 — сигнатуры `_deploy_node`/`_deploy_sub_server` → `NodeConfig`; C5 — `SSHDeployer` → `core/ssh_client.py`; D1 — маршруты `main.py` → `routing.py`; E1 — все модули `app.js` → `panel/static/modules/`; F1 — `ServerConnection` dataclass + `pick_ssh` в `save_backup_config`).
> Порядок фаз — по убыванию ценности/безопасности.
> Принцип: каждый шаг рефакторинга — отдельный PR, без изменения поведения. Тесты до и после.

---

## 0. Суть проблемы

Код рабочий, но четыре файла-монолита завязали логику на три разных «языка»:

| Файл | Строк | Проблема |
|------|-------|----------|
| `panel/static/app.js` | 5428 | 1 глобал, 782 функции, нет модулей |
| `sub-server/server.py` | ~~4563~~ → 1848 | HTML/CSS/JS вшито в `"""` строки (Фаза B: вынесено в `templates/web/`) |
| `ssh_deployer.py` | ~~2363~~ → 1159 | bash/awk встроены в Python-строки; maintenance-ветки → `deployers/maintenance.py` (C1); deploy-ветки → `deployers/panel_deployer.py` + `deployers/sub_deployer.py` (C3); сигнатуры деплоя → `NodeConfig` dataclass (C4); `SSHDeployer` → `core/ssh_client.py` (C5). Остался диспетчер + оркестрация |
| `main.py` | 1419 | самописный YAML, гигантские `do_GET`/`do_POST` |

Три самостоятельные болезни:
1. **Модульность** — нет границ, всё в общей области видимости.
2. **Шаблонизация** — разметка/скрипты вшиты в код, не вынесены.
3. **Разделение языков** — Python + HTML/CSS/JS + bash/awk смешаны в одном файле.

Плюс системная проблема: **7 дублирующихся наборов SSH-полей** (`vps_*`, `freedom_*`, `proxy_*`, `sub_vps_*`, `backup_vps_*`, `recovery_vps_*`, `update_vps_*`).

### Находки (обоснования, почему это болит)

| # | Где | Проблема | Почему болит |
|---|-----|----------|--------------|
| F1 | `main.py` | HTTP + YAML + конфиг + апдейтер + лаунчер в одном файле | Изменение YAML рискует сломать маршруты; тест `save_backup_config` требует импорта всего HTTP-сервера |
| F2 | `main.py` | Самописный YAML (~150 строк) | Самый хрупкий код в проекте: `_parse_yaml_scalar`/`_dump_yaml_simple`/`_load_yaml_simple` не умеют вложенные dict/якоря; крайний случай в `setup_backup.yml` = тихая потеря данных. Решение zero-dep оставляем, но покрываем тестами |
| F3 | `ssh_deployer.py` | Транспорт + оркестрация + embedded bash в одном файле | `run_deployment` — ~1272 строк `if/elif`; bash-строки без подсветки/linting/shellcheck |
| F4 | всё | Нет data model — всё `Dict[str, Any]`, 7 префикс-групп | Опечатка (`update_vps_hots`) молча резолвится в `None`; `save_backup_config` ведёт ручной список ~80 ключей; валидация SSH продублирована 7 раз |
| F5 | `app.js` | 5428 строк глобальных функций, нет IIFE/модулей | Коллизии имён; невозможно тестировать один concern отдельно; WebCrypto переплетён с UI |
| F7 | `ssh_deployer.py` | Embedded bash: `PANEL_DOMAIN_REWRITE_SCRIPT` (~140 строк), `LEGACY_COMPOSE_REWRITE_CMD` и др. | Нет shellcheck; хрупкий экранинг многострочных строк; правка скрипта = правка Python-файла |
| F9 | `server.py` | ~2000 строк HTML/CSS/SVG внутри Python-строк | Нет подсветки HTML; правка CSS = правка Python-файла |
| F10 | `ssh_deployer.py` | Захардкоженные пути/строки: `/opt/3x-ui-bootstRUp` (8+ раз), `PANEL_CONTAINER`, `PANEL_API_PORT` | Смена пути = 8+ правок; опечатка молча создаёт директорию или роняет runtime |

**Отклонённые находки из предыдущего плана** (обоснование решений):
- ~~F2→PyYAML~~ — zero-dep на Windows/macOS/Linux — осознанный дизайн (см. AGENTS.md TODO #1). Оставляем самописный парсер, закрываем тестами.
- ~~F6 services/ слой~~ — overengineering: у `main.py` один entry point, HTTP-маршруты уже понятны. Сервисный слой оправдан при нескольких потребителях бизнес-логики, тут их нет.
- ~~F8 MockTransport/RemoteTransport~~ — проект уже поднимает настоящие Docker-VPS-контейнеры (`tests/docker-compose.test.yml`, `Dockerfile.vps`) и гоняет реальный `SSHDeployer` через ssh. Это сильнее любого мока.

---

## Фаза A: Страховка (без изменения поведения) — [ВЫПОЛНЕНО]

> **Статус**: ВЫПОЛНЕНО. Создана директория `tests/unit/` (без `__init__.py` для совместимости с namespace/runner), добавлены 40 тестов.
> Запуск: `.python_env/bin/python3 -m unittest discover -s tests/unit` (выполняются за ~0.005с, все зелёные).
> Тесты написаны по принципу black-box (по ожидаемому поведению и инвариантам безопасности, а не по внутренней реализации).

### С чем уже работают тесты (НЕ трогаем, используют как основу)
- Интеграция ядра `run_deployment`: `tests/deploy/test_deploy_*.py` (freedom/proxy/sub/
  cascade/cascade_sub/freedom_sub) против Docker-VPS.
- `validate_deployment_config`: `tests/test_validation_and_fallbacks.py`.
- `get_bundle_bytes`: `tests/test_decoy_manager.py`.
- `derive_sub_path`/`derive_sub_server_path`: `tests/test_validation_and_fallbacks.py:239`.
- Порт-менеджмент `main`: `tests/test_server_port_management.py`.
- UI E2E (playwright): `tests/ui/`.
- Обновление/changelog: `tests/test_changelog_update.py`.

### A1, A1.5, A1.6, A2. Что и как реализовано

1. **`tests/unit/test_yaml_config_security.py`** (13 тестов):
   - **`_parse_yaml_scalar`**: парсинг booleans (`true`/`false`/`yes`/`no`/`on`/`off`), nulls (`null`/`none`/`~`), чисел (`int`, `float`), экранированных строк (`\n`, `\t`, `\"`, `''`) и инлайн-комментариев.
   - **`_dump_yaml_simple`**: проверка экранирования строк с двоеточиями, решётками, скобками, кавычками; корректная обработка пустых секций.
   - **Roundtrip и идемпотентность**: `_load_yaml_simple(_dump_yaml_simple(data)) == data` для сложных конфигов; повторный дамп выдаёт байт-в-байт идентичный результат.
   - **Security (критично)**: проверка, что пароли (`*password*`) и SSH-ключи (`*_key`) **никогда** не попадают в `setup_backup.yml` на диске. Проверена защита от инъекций sensitive-полей и очистка при чтении в `load_backup_config`.

2. **`tests/unit/test_deployment_parsing.py`** (17 тестов):
   - **`parse_deployment_results`**: извлечение URL панели и клиентов из маркеров `===RESULT_JSON_START===` ... `===RESULT_JSON_END===`.
   - **Отказоустойчивость**: корректная обработка отсутствующих маркеров, перевёрнутых маркеров, нескольких маркеров (берётся первый блок), пустого вывода, битого JSON.
   - **Fuzzing (A1.5)**: устойчивость к ANSI escape-кодам (`\x1b[32m`), неожиданным типам клиентов (`null`, `int`, `list`), гигантским строкам (>100Кб). Функция не падает с unhandled exception, а отдаёт безопасный дефолт `("", [])`.
   - **`extract_domain_from_url`**: корректное извлечение хоста из схем `http`, `https`, `vless`, с портами, путями, IP-адресами.
   - **`_sub_server_sync_cmd`**: проверка генерации bash-команды архивации/восстановления с флагами `preserve=True` (сохранение `nodes.json`/`force-subs.yml`) и `preserve=False`.

3. **`tests/unit/test_core_signatures.py`** (10 тестов):
   - Зафиксированы точные контракты и сигнатуры через `inspect.signature`:
     * `ssh_deployer.run_deployment(config, log_callback, cancel_check=None)`
     * `ssh_deployer.parse_deployment_results(output_text)`
     * `ssh_deployer.derive_sub_path(secret)` / `derive_sub_server_path(secret)`
     * `ssh_deployer.resolve_sub_server_urls(proxy_sub_url, freedom_sub_url)` (критично: monkey-patched в tests/overrides)
     * `ssh_deployer.extract_domain_from_url(url)`
     * `ssh_deployer._sub_server_sync_cmd(remote_dir, preserve)`
     * `ssh_deployer.SSHDeployer` методы (`exec_command`, `download_file`, `test_connection`)
     * `main.save_backup_config(data)` / `load_backup_config()`
     * `main._dump_yaml_simple(data)` / `_load_yaml_simple(text)` / `_parse_yaml_scalar(val_str)`
     * `main.fetch_xui_versions()` / `check_for_update(force=False)` / `list_backup_files(folder)`

4. **Интеграционный baseline**:
   - Запуск полного сьюта unit-тестов проекта (`.python_env/bin/python3 -m unittest discover -s tests -p "test_*.py"`) проходит без ошибок. Baseline зафиксирован.

---

## Фаза B: `sub-server/server.py` (шаблонизация) — быстрый выигрыш

> **Статус**: ВЫПОЛНЕНО (B1 + B3). `server.py`: 4563 → 1848 строк. B2 (JS наружу) отложен как опция.

### Что сделано

- `PAGE_TEMPLATE` (бывшие строки 127–2479) → `sub-server/templates/web/dashboard.html` (99 373 байт).
- `LOGIN_TEMPLATE` (2481–2851) → `sub-server/templates/web/login.html` (16 136 байт).
- В `server.py` (~127–136) добавлены `WEB_TEMPLATE_DIR` и `_load_web_template(name)`: `PAGE_TEMPLATE = _load_web_template("dashboard.html")`, `LOGIN_TEMPLATE = _load_web_template("login.html")`.
- Все `__VAR__`-плейсхолдеры и цепочка `.replace()` не тронуты — подстановка работает как раньше.
- Docker-синхронизация (критичный нюанс из плана):
  - `Dockerfile-python` → добавлено `COPY templates/web /app/templates/web`.
  - `docker-compose.yml.template` → добавлен volume `- ./sub-server/templates/web:/app/templates/web`.
  - `get_bundle_bytes()` проверен построением бандла: `sub-server/templates/web/{dashboard,login}.html` попадают в tar.gz (exclusion list не трогает `sub-server/templates/web/`).

### Как делалось (важный урок extraction)

- Извлекать **вычисленные** строки (импорт старой версии модуля из git HEAD и дамп их значений), а НЕ сырой исходник из `"""`-блока. Сырое извлечение ломает Python escape-обработку: `\\/` → `\/` в JS-регэкспах (5-байтовая разница, расхождение на позиции 88030).
- После переизвлечения оба файла байт-в-байт идентичны оригинальным строкам (`identical=True`).

### Проверка (B3)

- `compileall` + `py_compile` — OK.
- Тесты зелёные: 40 unit (`tests/unit`), sub-server integration (`test_sub_server_nodes`, `test_sub_server_https`, `test_deploy_sub_server`), decoy/validation (`test_decoy_manager`, `test_validation_and_fallbacks`).
- Smoke-рендер: dashboard 200 (содержит `node-type-badge`, имена клиентов; нет `__SECTIONS__`/`__API_NODE__`), login 200 (содержит «Пароль»; нет `__ERROR_BLOCK__`/`__LOGIN_ACTION__`); запрос без cookie → 302 на login (корректно).
- Реальный деплой пользователя: `update_sub` на VPS прошёл успешно (шаг `COPY templates/web` DONE, контейнеры подняты, SSL OK, «Subscription Server updated successfully; clients and nodes preserved!»).

### Эксплуатационные последствия (важно!)

- **`update_sub`** перегенерирует compose из шаблона → применяет изменения шаблонов на любом сервере (и старом, и новом).
- **`restart_sub`** только пересоздаёт контейнер по существующему `working/docker-compose/docker-compose.yml` — НЕ перегенерирует. На сервере, деплоенном до Фазы B, контейнер упадёт с `RuntimeError: cannot load web template` (нет `/app/templates/web`). Лечение: сначала `update_sub`.

### Побочная находка (исправлено вне плана B)

- При верификации найден предсуществующий баг рендера карточек результата: голый `else` в `app.js` (~строка 3663) для ЛЮБОГО не-панельного режима рендерил фейковую карточку «Панель управления 3X-UI» с URL `https://Server/` (проявился после первого `update_sub`).
- Фикс: `} else {` → `} else if (mode === 'single' || mode === 'proxy_only' || mode === 'freedom_only' || mode === 'freedom_component') {`.
- Причины, почему логи не ловили: логи = stdout бэкенда (SSE), карточка = фронт-рендер `app.js` после завершения; тестов на карточки не было вовсе.
- Добавлен E2E `tests/ui/test_ui_result_cards.py` (Playwright): 10 проверок — 9 maintenance-режимов (`update_sub`, `restart_sub`, `backup_sub`, `rollback_sub`, `backup`, `recovery`, `restart_panel`, `restart_server`, `update_3xui`) без фейковой панельной карточки + позитивный контроль `freedom_only` (реальная панельная карточка рендерится). Доказано, что тест ловит регрессию: при откате фикса падает на `update_sub`. Приёмы: мок `/api/deploy` + `/api/status`; hidden selects бэкапов (`recovery_backup_file`, `rollback_sub_backup_file`) заполняются через `set_hidden_select()` (evaluate + change, валидация читает `select.value`); `/api/backups` мокнут.
- Раннеры: `run_ui_parallel.py` автоподхватывает `test_ui_*.py` по glob — тест попадает в `all`/`parallel`.

### Прочее / отложено

- `style.css` и `app.js` (внешние) НЕ выносились — встроенная `.replace()`-подстановка в `server.py` работает, отдельные файлы появились бы без реального pain point. Переделка отложена (см. B2 ниже).
- **B2 (опция, не делается)**: JS-функции внутри `Handler` → `.js` + `src="..."`; `Handler` разбить на «логику запросов» и «генерацию HTML». Отложено как низкоприоритетное.

---

## Фаза C: SSH-транспорт и `ssh_deployer.py`

### C1. Разбить orchestration по поведенческим срезам — [ВЫПОЛНЕНО]
- Maintenance-срез вынесен первым: `deployers/maintenance.py` (backup, recovery, update/update_3xui,
  restart_panel/restart_server, restart_sub/update_sub/backup_sub/rollback_sub).
- Создан пакет `deployers/` (namespace-пакет, PEP 420 — `__init__.py` удалён по решению
  пользователя; `from deployers import maintenance` работает и тесты зелёные);
  `ssh_deployer.py` — 2483 → 1854 строк.
- `run_deployment` сохранил публичную сигнатуру и маршрутизацию режимов; ветки делегируют
  через отложенный `from deployers.maintenance import ...` (ломает циклический импорт: maintenance
  импортирует из ssh_deployer наверху).
- В maintenance-функции переданы зависимости как параметры: `prepare_decoy_files` (замыкание
  `run_deployment`, используется и deploy-ветками), `change_ssh_port`/`new_ssh_port`/`updated_ssh_ports`
  (dict мутируется до return — поведение сохранено).
- Тела веток перенесены дословно (сверено диффом с HEAD: только сигнатуры/отступы).
- Проверено: 40 unit + 22 validation/changelog зелёные; deploy-интеграции и UI E2E не затронуты
  (требуют docker/playwright — гонять в финальном прогоне перед мержем).
- Осталось после C1: panel/cascade → `deployers/panel_deployer.py`, sub-only → `deployers/sub_deployer.py`
  (выполнено в C3 ниже).

### C2. Вынести embedded bash/awk в файлы — [ВЫПОЛНЕНО]
- `PANEL_DOMAIN_REWRITE_SCRIPT` → `common/remote_scripts/panel_domain_rewrite.sh` (6781 байт).
- `LEGACY_COMPOSE_REWRITE_CMD` → `common/remote_scripts/legacy_compose_rewrite.sh` (590 байт).
- `LEGACY_TEMPLATES_SYMLINK_CMD` → `common/remote_scripts/legacy_templates_symlink.sh` (197 байт).
- Извлечено программно (ast.literal_eval) — байт-точное совпадение, сверено после загрузки.
- `ssh_deployer.py`: константы теперь читаются через `_read_remote_script()` (`os.path.join(REPO_ROOT, "common", "remote_scripts", ...)`), имена сохранены — `deployers/maintenance.py` импорты не менялись.
- `get_bundle_bytes()`: подтверждено — все 3 файла попадают в tar-бандл (exclusion list не трогает `common/`).
- Валидация: `bash -n` для всех 3; py_compile; значения загруженных констант === содержимое файлов (MATCH ×3); unit-тесты (10+17) зелёные.

### C3. Разбить `run_deployment` на поведенческие модули — [ВЫПОЛНЕНО]
- `deployers/panel_deployer.py` (551 строка) — `deploy_single` (single/proxy_only/freedom_only/
  freedom_component), `deploy_freedom_sub` (freedom+sub-server, 2 стадии), `deploy_cascade`
  (cascade/cascade_sub, 2-3 стадии). Тела веток перенесены дословно (сверено диффом строк:
  только сигнатуры + перенос общих преамбульных деклараций внутрь функций).
- `deployers/sub_deployer.py` (114 строк) — `deploy_sub_only`.
- `ssh_deployer.py::run_deployment` — 2483 → 1854 (C1) → **1349 строк**: диспетчер из 9 делегирований.
- **Отклонение от буквального плана**: `_deploy_node`, `_deploy_sub_server`, `_sub_server_sync_cmd`
  **остаются в ssh_deployer.py** как shared-хелперы — они импортируют `SSHDeployer`/`get_bundle_bytes`
  из ssh_deployer; перенос в deployers/ создал бы циклический импорт. По плану C5 они уедут в
  `core/ssh_client.py`. Снапшоты тестов (`test_core_signatures`, `test_deployment_parsing`)
  фиксируют `ssh_deployer._sub_server_sync_cmd` — сигнатура сохранена.
- Другие импорты деплой-модулей из ssh_deployer: `_change_remote_ssh_port`, `derive_sub_path`,
  `derive_sub_server_path`, `extract_domain_from_url`, `parse_deployment_results`, `resolve_sub_server_urls`.
- Каждая verify: 40 unit + 22 validation/changelog зелёные (после всех правок); `py_compile` OK.
  deploy-интеграции и UI E2E не гонялись (требуют docker/playwright — финальный прогон перед мержем).

### C4. Сократить сигнатуры — [ВЫПОЛНЕНО]
- Введён `@dataclass NodeConfig` в `ssh_deployer.py`: `host, port, user, password,
  key_data, env_vars, cancel_check, bundle_source_dir, decoy_files`.
- `_deploy_node(node: NodeConfig, log)` и `_deploy_sub_server(node: NodeConfig, log)`
  — 10 аргументов → 2. Публичное имя и поведение сохранены, всё внутри репо.
- Обновлены все 7 вызовов: `deployers/panel_deployer.py` ×5, `deployers/sub_deployer.py` ×1,
  `deployers/maintenance.py` ×1.
- **Отклонение от плана**: шаг «адаптеры со старыми сигнатурами» пропущен — внешних
  потребителей нет (тесты и overrides сигнатуры не фиксируют, main.py не вызывает;
  проверено grep). Адаптеры были бы мёртвым кодом с первого дня.
- Проверено: 40 unit + 22 validation/changelog зелёные; `py_compile` OK, импорты OK.

### C5. Вынести `SSHDeployer` в модуль — [ВЫПОЛНЕНО]
- `core/ssh_client.py` (219 строк) — низкоуровневый async SSH/SCP враппер
  (`SSHDeployer` + `ANSI_ESCAPE`/`strip_ansi`). Тело класса перенесено дословно
  (сверено диффом: байт-в-байт идентично).
- `ssh_deployer.py` — 1349 → 1141 строк: транспорт удалён, осталась оркестрация.
  Публичный импорт `from core.ssh_client import SSHDeployer` сохраняет
  `ssh_deployer.SSHDeployer` (проверено: тот же объект класса; main.py:19,
  tests/overrides, deployers-модули работают без правок).
- `import tempfile` удалён из `ssh_deployer.py` (стал мёртвым после выноса);
  мёртвый `import base64` (был до C5) намеренно не тронут.
- `get_bundle_bytes()`: `core/` добавлен в exclusion (локальный транспорт remote
  не нужен, аналогично `deployers/`); проверено — 0 записей `core/` в бандле.
- Проверено: 40 unit + 22 validation/changelog зелёные; `py_compile` OK.

### C6. Константы наружу (F10) [ВЫПОЛНЕНО (Python-сторона)]
- Создан `constants.py`: `REMOTE_DIR = "/opt/3x-ui-bootstRUp"`, `PANEL_CONTAINER = "3xui"`, `PANEL_API_PORT = "2053"`.
- `ssh_deployer.py` (`_deploy_node`, `_deploy_sub_server`) и `deployers/maintenance.py`: plain-Python `remote_dir = REMOTE_DIR` (5 вхождений), `_sub_server_sync_cmd(REMOTE_DIR, ...)` (1).
- Embedded bash-строки (`cd /opt/...`, `WORK_DIR="..."`, `caddy_cmd`) намеренно НЕ тронуты — remote IaC.
- Без изменений поведений: `py_compile` OK, импорты OK, 0 plain-Python вхождений осталось.
- `common/constants.sh` (bash-зеркало) — отложено до решения по remote IaC (см. «Что НЕ делать»); в setup.sh значения оставлены.

---

## Фаза D: `main.py`

### D1. Маршруты из гигантских `do_GET`/`do_POST` — [ВЫПОЛНЕНО]
- Создан `routing.py` (542 строки): `handle_get`/`handle_post`/`handle_delete`
  диспетчеры + отдельные функции-хендлеры (`_get_*`/`_post_*`), тела перенесены
  дословно (менялись только `self.` → `handler.` и `global`-глобалы → `M.`).
- `main.py` `WebUIHandler.do_GET/do_POST/do_DELETE` сведены к 3 ленивым импортам
  (`import routing`), класс и сигнатуры сохранены — UI-тесты, которые поднимают
  реальный `ThreadingHTTPServer(WebUIHandler)` и патчат `main`-атрибуты, работают.
- **Антициклический трюк**: `routing.py` делает `import main as M` наверху и читает
  всё глобальное состояние через `M.` (не `from main import ...`) — чтобы
  переприсваивание модульных атрибутов во время тестов (`SERVERS_FILE`,
  `is_deploying` и т.д.) было всегда видимо и не было циклического импорта.
- `urllib.parse` импорт удалён из main.py (использовался только маршрутами).
- Проверено: 62 unit/validation зелёные; live-HTTP smoke 15/15 маршрутов (GET/POST/DELETE,
  отдача статики, SSE, 404, валидация); `py_compile` OK.

### D2. YAML через стандартную библиотеку (пересмотреть requirement)
- `_dump_yaml_simple`/`_load_yaml_simple` (~150 строк) — самописный YAML ради zero-dependency.
- **Оставлено по дизайну** (см. AGENTS.md TODO #1): гарантия zero-зависимостей на Windows/macOS/Linux.
- **Действие**: если требование zero-dep остаётся — минимум покрыть парсер unit-тестами (A1); иначе — рассмотреть `PyYAML` и удалить самописный код.

---

## Фаза E: `panel/static/app.js` (модульность) — самая большая

### E1. Split на ES-модули
Так как файл — `<script>` без сборщика, перейти на `type="module"` или IIFE-модули. Целевая структура:
```
panel/static/modules/
  crypto.js      # WebCrypto PBKDF2/AES-GCM, мастер-пароль, авто-миграция
  servers.js     # drawer сохранённых VPS, lock, edit, quick-select
  logs.js        # SSE-стрим, auto-scroll, статус-бейджи
  forms.js       # переключение режимов, валидация, основная логика
  topology.js    # SVG-диаграмма
  md5.js         # вынести самописный md5 из app.js (177–288)
  ui.js          # toast/dialog/alert (перезапись window.alert/confirm)
  deploy.js      # управление деплоем, старт/стоп (без UI-части SSE)
```
- **Шаг**: сначала вынести `md5`/`derivePanelPaths`/`ui` — изолированные, безопасные, без зависимостей. Потом `crypto`, `topology`, `logs`, потом `forms`/`servers` (самая связанная часть).
- [ВЫПОЛНЕНО] `modules/ui.js` создан (ui + md5 + derive, verbatim-копия строк 1–303 app.js, подключён обычным `<script>` перед app.js — глобальные функции сохранены); app.js 5460 → 5157 строк. `modules/crypto.js` создан (deriveKeyV1/V2, vault cookie, getPayloadVersion, encryptData/decryptData — 8 чистых crypto-функций, window-экспорт для app.js); app.js 5157 → 5081 строк. `modules/topology.js` создан (renderTopologyDiagram, 510 строк verbatim + window-экспорт); app.js 5081 → 4573 строки. `updateSecretHashPreviews` вынесена в ui.js (top-level, глобальная через function declaration); app.js 4573 → 4528. `copyToClipboard` вынесена в ui.js (function declaration, глобальная); app.js 4528 → 4515. `modules/logs.js` создан (appendLog + initProgressIndicator + updateProgressIndicator, 105 строк verbatim + window-экспорт + терминал-листенер); app.js 4515 → 4410. `fetchBackupList` вынесена в ui.js (async function); app.js 4410 → 4346. QR-модалка (showQrModal/hideQrModal + DOM-const + listeners, 64 строки verbatim + window-экспорт) вынесена в ui.js; app.js 4346 → 4276. Changelog+Happ Routing модалки (179 строк verbatim + window-экспорт) вынесены в ui.js; app.js 4276 → 4097. `modules/servers.js` создан (весь Server Manager Sidebar Logic: sm*-const, драг-сортировка, cryptoKey/serversList state, fetchServers/saveServersToBackend/renderSavedServers/promptMasterPassword/submitMasterPassword/restoreVaultKeyFromCookie/setEditingMode/doSaveServer/initServerDropZones + модалки, 1013 строк verbatim + window-экспорт 11 функций/аксессоров ВНУТРИ DOMContentLoaded); app.js 4097 → 3091. Внешние ссылки переведены на мосты: window.getServersList()/setServersList() (авто-save panel_url при деплое), window.saveServersToBackend/renderSavedServers, window.initServerDropZones/fetchServers, window.__updateBackupName, window.__getGlowRefresher. SSE-стрим деплоя (`startDeployLogStream(onDone)`, 11 строк verbatim + window-экспорт, EventSource+onmessage/onerror) и `btnCopyLogs` listener (7 строк verbatim) вынесены в logs.js; app.js 3091 → 3066. Forms-блок (getSelectedMode, updateStep3Header, updateModeUI + радио-listener, wizard showStep + кнопки шагов, glow-валидация REQUIRED_FIELDS/collectPasswordErrors/applyGroupGlow/getErrorFieldIds/applyGlowForEmptyFields/validateRequiredPasswords/getFieldValue/applyPasswordGlow/clearPasswordGlow) вынесен в forms.js (~646 строк, все verbatim), app.js 3066 → 2409; мосты `window.__resetSSHValidation`, `window.__getGlowRefresher` + экспорты `window.getSelectedMode/updateModeUI/showStep/getFieldValue/applyGlowForEmptyFields/validateRequiredPasswords`; index.html подключён forms.js после servers.js. `modules/deploy.js` создан (весь deploy-блок: btnStartDeploy/btnStopDeploy константы+listeners, сборка payload для всех 12+ режимов, checkFinalStatus c рендером карточек/клиентов/авто-save panel_url, 792 строки verbatim + window.checkFinalStatus); app.js 2409 → 1640 строк; мосты window.__getLatestFetchedXuiVersion/__saveCurrentConfig; terminalLogs взят из глобальной области logs.js (дубль-объявление удалено), мёртвая isUserScrolledUp удалена; index.html подключён deploy.js после forms.js перед app.js. E1: все модули вынесены.
- `index.html` — подключить модули.
- **Критичный нюанс ES Modules**: при `<script type="module">` функции не попадают в глобальный `window`. Перед переводом убедиться, что инлайновые атрибуты (вроде `onclick="..."`) заменены на `addEventListener`, либо нужные функции явно экспортированы в `window` ради совместимости с тестами Playwright (`tests/ui/`).

### E2. Убрать глобальную подмену `window.alert`/`confirm` — [ВЫПОЛНЕНО]
- Удалены `window.alert = ...` и `window.confirm = ...` из `modules/ui.js` (12 строк).
  `showAlert`/`showConfirm` остаются глобальными (window-экспорт) — прямая замена.
- Единственный вызов `alert(...)` в `forms.js` переведён на `showAlert(...)`; bare `alert()`/`confirm()`
  в `panel/static` больше нет (проверено grep).
- Нативные `window.alert`/`window.confirm` восстановлены как есть браузерные — код панели их не использует.
- Проверено: `node --check` чист, Playwright E2E `test_ui_button_notifications` зелёный
  (кастомные модалки + 0 native dialogs), 0 pageerrors.

---

## Фаза F: единая модель сервера (сквозная проблема)

### F1. Unified `ServerConnection` — [ВЫПОЛНЕНО]
- Сейчас 7 наборов ключей (`vps_*`, `freedom_*`, `proxy_*`, `sub_vps_*`, `backup_vps_*`, `recovery_vps_*`, `update_vps_*`).
- **Действие**: единая dataclass `ServerConnection` (host, port, user, password, key) + маппинг старых ключей → модель на границе парсинга формы.
- **Сделано**:
  - `@dataclass ServerConnection` в `ssh_deployer.py` (рядом с `NodeConfig`): `from_config(config, prefix)` читает `<prefix>_host/_port/_user/_password/_key`; `validate(label)` возвращает ровно те же сообщения, что legacy `_check_ssh`.
  - `validate_deployment_config`: `_check_ssh(host_key, port_key, user_key, pass_key, key_key, label)` c 6 аргументами → `_check_ssh(prefix, label)`; 10 вызовов сокращены (`vps`, `freedom`, `proxy`, `sub_vps` ×4, `backup_vps`, `recovery_vps`, `update_vps`). Вся SSH-логика валидации теперь в одном месте.
  - `main.py: save_backup_config`: добавлен `pick_ssh(prefix, auth_type_key, *extra)`; 7 секций (`freedom_node`, `proxy_node`, `standard_node`, `sub_server`, `backup_node`, `recovery_node`, `update_node`) переведены с ручных списков на него. `panel_and_clients` не тронут (не SSH-роль).
  - **Нюанс**: `*_auth_type` НЕ единообразен — `sub_auth_type`, `backup_auth_type`, `recovery_auth_type`, `update_auth_type` без `_vps` (в отличие от `vps_auth_type`/`freedom_auth_type`/`proxy_auth_type`). Поэтому `pick_ssh` принимает auth_type_key явно; унификация имён решена в F2 (authBase = `prefix.endsWith('_vps') ? prefix.slice(0, -4) : prefix`).
  - **Проверка**: эквивалентность `save_backup_config` до/после (те же 80 не-секретных ключей в тех же секциях, секреты не пишутся) + 25 unit (validation + core signatures) зелёные. Формат `setup_backup.yml` не изменён (обратная совместимость).
- **Порядок**: не ломать сохранённый `setup_backup.yml` — маппить при чтении/записи; формат файла можно оставить (обратная совместимость) или мигрировать с запасным парсером.
- **Побочный выигрыш**: `validate_deployment_config` — убрать 7-кратное дублирование `_check_ssh(key_prefix, ...)`, заменить одной `ServerConnection.validate()`; `save_backup_config` — заменить ручной список ~80 ключей сериализацией dataclass.
- Выполнять после стабилизации C и D, но до крупного E: backend-модель должна стать
  устойчивой границей до унификации frontend-полей.

### F2. Переиспользуемый frontend-селектор сервера [ВЫПОЛНЕНО]
- Вынести повторяющиеся поля ввода SSH в один HTML-компонент/шаблон, вместо копипасты по секциям формы.
- Решение: `<template id="tpl-ssh-fields">` с плейсхолдерами `{{P}}` (prefix) / `{{A}}` (authBase) + JS-рендер `renderSshFields()` в `forms.js` DOMContentLoaded.
- 7 секций (`data-ssh-prefix` хуки): vps, freedom, proxy, sub_vps, backup_vps, recovery_vps, update_vps.
- authBase derivation: `prefix.endsWith('_vps') ? prefix.slice(0, -4) : prefix` — покрывает non-uniform id-имена (`subPassGroup` vs `vpsPassGroup`).
- Все 56 IDs + 7 auth-toggle работоспособны, 0 pageerrors, `node --check` чист.

---

## Фаза G: стратегический паттерн режимов (опция, самое дальнее)

### G1. Python-реестр стратегий — [ВЫПОЛНЕНО]
- Создан `deployers/strategies.py`: `ModeStrategy` (modes, validate, run) + `RunContext`
  (bundle_dir, change_ssh_port, new_ssh_port, updated_ssh_ports, prepare_decoy_files).
- 9 стратегий → плоский `STRATEGIES: Dict[str, ModeStrategy]` (18 модов, все покрыты).
  Группы с общим кодом делят валидатор/runner (`single/freedom_component` → `deploy_single`;
  `update/update_3xui` → `deploy_update`; `update_vps`-группа и sub-ops — отдельные runners).
- `ssh_deployer.py`: `validate_deployment_config` — lookup `STRATEGIES[mode].validate(config)`;
  `run_deployment` — lookup `.run(config, log, cancel_check, ctx)`. Дублирующие if/elif удалены
  (dispatch-блок 958-1038: 81 строка → 14).
- Импорт ленивый (`from ssh_deployer import ServerConnection` внутри `_check_ssh`) — циклов нет.
- **Поведенческая сверка**: 28 конфигов старой (git HEAD) vs новой валидации — 27/28 идентичны.
  Расхождение на `bogus_mode`: старый код пропускал неизвестный режим (валидация True → dispatch
  падал в конец → `None`), новый — явная ошибка "Неизвестный режим деплоя". Осознанный багфикс
  (тихий fail → явный), тесты на него не завязаны.
- Dispatch-тест: 18 модов → правильный деплойер + правильный kwarg-набор (mock-сверка).
- `py_compile` + 40 unit-тестов зелёные. Поведение деплоя не менялось.

### G2. Фронтенд-валидация через `/api/modes` — [ВЫПОЛНЕНО]
- Каскадные `if/elif` по `mode` в `app.js`/`forms.js` (REQUIRED_FIELDS) — нарушение Open/Closed.
- **Действие**: endpoint `/api/modes` отдаёт schema валидации из `STRATEGIES` (поля, обязательность,
  группы any-полей); `forms.js` строит REQUIRED_FIELDS динамически вместо хардкода.
- Риск: высокий (фронтенд — 12 режимов, E2E-покрытие). Зависит от G1 (готово).
- Реализация: `MODES_SCHEMA` (52 поля + 2 группы, `kind: group|field`, SSH password/key поля
  помечены `authField`/`authValue`) в `deployers/strategies.py`; `routing.py` — `GET /api/modes`
  → `{"modes": MODES_SCHEMA}`; `forms.js` — `loadRequiredFields()` (memoized fetch, lazy) собирает
  REQUIRED_FIELDS, `when` для auth-полей регенерируется из authField/authValue;
  `validateRequiredPasswords` стал `async` (await схемы до первой валидации), `deploy.js` — `await`.
- **Поведенческая сверка**: 52 поля + 2 группы из схемы = старый REQUIRED_FIELDS из git HEAD
  (ids, порядок, step, modes, message идентичны; when-поля ≡ auth-пары по исходному JS-тексту).
- `/api/modes` smoke-проверен на живом сервере (54 правила). `node --check` + `py_compile` чисты,
  40 unit-тестов зелёные. Поведение валидации не менялось.

---

## Целевая структура файлов (после всех фаз)

```
3x-ui-bootstrup/
├── main.py                        # HTTP-сервер + роутинг (~400 строк)
├── routing.py                     # Диспетчер маршрутов (из do_GET/do_POST)
├── constants.py                   # PANEL_CONTAINER, PANEL_API_PORT, remote_dir
├── core/
│   └── ssh_client.py              # SSHDeployer (из ssh_deployer.py)
├── ssh_deployer.py                # Оркестрация деплоя (режимы, НЕ транспорт)
├── deployers/
│   ├── panel_deployer.py          # single + cascade + _deploy_node
│   ├── sub_deployer.py            # _deploy_sub_server, _sub_server_sync_cmd
│   └── maintenance.py             # backup/restart/update/recovery
├── common/
│   ├── constants.sh               # source в setup-скриптах
│   ├── remote_scripts/            # *.sh, загружаются Path.read_text()
│   │   ├── panel_domain_rewrite.sh
│   │   ├── legacy_compose_rewrite.sh
│   │   └── legacy_templates_symlink.sh
│   └── setup.sh                   # (unchanged)
├── models.py                      # ServerConnection, NodeConfig dataclass
├── panel/
│   ├── setup.sh                   # (unchanged)
│   └── static/
│       ├── index.html             # подключает ES-модули
│       ├── style.css
│       └── modules/
│           ├── crypto.js  ui.js  servers.js  deploy.js
│           ├── forms.js  topology.js  logs.js  md5.js
├── sub-server/
│   ├── server.py                  # Роутинг + прокси (~400 строк)
│   ├── templates/
│   │   ├── web/
│   │   │   ├── dashboard.html  login.html  style.css  app.js
│   │   ├── caddy/                 # (unchanged)
│   │   └── docker-compose/        # (unchanged)
│   └── setup.sh                   # (unchanged)
└── tests/                         # tests/deploy/, tests/ui/, tests/vpn/ + tests/unit/
    └── unit/                      # Чистые unit-тесты ядра (без __init__.py)
        ├── test_yaml_config_security.py
        ├── test_deployment_parsing.py
        └── test_core_signatures.py
```

---

## Порядок, риски и оценка

| Приоритет | Фаза | Ценность | Риск | Статус |
|-----------|------|----------|------|--------|
| 1 | A (тесты) | основа | низкий | **ВЫПОЛНЕНО (40 тестов)** |
| 2 | B (server.py) | высокая, быстрая | низкий | **ВЫПОЛНЕНО** (4563→1848; шаблоны + подвязка Docker/bundle; `test_ui_result_cards.py` как бонус) |
| 3 | C1/C3 (orchestration-срезы) | высокая | средний | **C1+C3 ВЫПОЛНЕНО** (maintenance → `deployers/maintenance.py`; panel/cascade → `deployers/panel_deployer.py`; sub-only → `deployers/sub_deployer.py`). **C6 ВЫПОЛНЕНО** (Python-сторона: `constants.py` + `REMOTE_DIR` в 6 точках; embedded bash не тронут). **C2 ВЫПОЛНЕНО** (3 bash → `common/remote_scripts/*.sh`, байт-точное извлечение, `bash -n` OK; `ssh_deployer.py` → 1038 строк). |
| 4 | C5 (SSH-транспорт) | высокая | средний | **ВЫПОЛНЕНО** (`SSHDeployer` → `core/ssh_client.py`) |
| 4a | C4 (сигнатуры `_deploy_node`/`_deploy_sub_server`) | средняя | низкий | **ВЫПОЛНЕНО** (`NodeConfig` dataclass; 10 аргументов → 2) |
| 5 | D (main.py) | средняя | средний | **D1 ВЫПОЛНЕНО** (`routing.py`; маршруты из `do_GET/do_POST/do_DELETE`; `main.py` 1419 → 987 строк) |
| 6 | F (модель сервера) | средняя | средний | **F1+F2 ВЫПОЛНЕНО** (`ServerConnection` + `_check_ssh(prefix, label)` + `pick_ssh`; `<template>` + `renderSshFields()` — 7 секций, 56 IDs) |
| 7 | E (app.js) | высокая | высокий | **E1+E2 ВЫПОЛНЕНО** (8 ES-модулей: ui/crypto/topology/logs/servers/forms/deploy; app.js 5460→1638; E2: window.alert/confirm совместимость убрана) |
| 8 | G (стратегии) | опция | высокий | **G1+G2 ВЫПОЛНЕНО** (9 `ModeStrategy` → `STRATEGIES` на 18 модов в `deployers/strategies.py`; `validate_deployment_config`/`run_deployment` — data-driven; 28-кейс сверка, 1 осознанный багфикс bogus_mode; 18-мод mock-dispatch + 40 тестов зелёные). **G2**: `GET /api/modes` + `MODES_SCHEMA` (52 поля + 2 группы) → `forms.js` строит REQUIRED_FIELDS динамически; 52+2 сверены со старым массивом 1:1 |

**Золотое правило**: каждый поведенческий срез = отдельный PR. Поведение не меняется,
публичные импорты и сигнатуры временно сохраняются адаптерами, тесты зелёные до/после.
Не объединять перенос шаблонов, маршрутизации и бизнес-логики в один PR.

---

## Что НЕ делать

- Не переписывать `setup.sh`/`sub-server/setup.sh` как часть рефакторинга (это remote IaC, ломается легко). Константы в них — только через `common/constants.sh` source.
- Не убирать zero-dependency YAML без явного решения стейкхолдера.
- Не вводить сборщик фронта (webpack/vite) — проект без node-тулчейна; ES-модули достаточно.
- Не вводить MockTransport/RemoteTransport — Docker-VPS-интеграция уже покрывает тестируемость транспорта.
- Не вводить services/-слой между HTTP и бизнес-логикой — один entry point, нет нескольких потребителей.
- Не мигрировать `subs.yml`→`nodes.json` тут (уже сделано в AGENTS.md TODO #2).

---

## Migration Phase: `geodata-persistence` (временный код обратной совместимости)

Все временные куски кода, добавленные для автоматической миграции старых серверов (задеплоенных до фикса `a8eac7c`), помечены маркером `[MIGRATION PHASE: geodata-persistence]` (`grep -rn "MIGRATION PHASE: geodata-persistence"`).

### Что делает миграция
При запуске `update_3xui` (`panel_update.sh`), `restart_panel`, `recovery` или `panel_recover.sh` на старом сервере автоматически:
1. Создаёт `working/geodata/` и спасает `geoip-hydraponique.dat` / `geosite-hydraponique.dat` из текущего контейнера `3xui:/app/bin/` (либо докачивает их с Hydraponique CDN, если на хосте и в контейнере их нет).
2. Патчит старый `working/docker-compose/docker-compose.yml`, добавляя в сервис `3xui` `entrypoint`, монтирование `- ./working/geodata:/app/geodata` и `XRAY_LOCATION_ASSET: "/app/bin"` (с валидацией через `docker compose config` перед перезаписью).

### Что удалить, когда все старые серверы будут обновлены
- `common/remote_scripts/migration_geodata_compose.sh` (удалить файл)
- `ssh_deployer.py` (`MIGRATION_GEODATA_COMPOSE_CMD`)
- `deployers/maintenance.py` (блоки `# [MIGRATION PHASE: geodata-persistence]` в `deploy_recovery` и `deploy_restart`, а также импорт `MIGRATION_GEODATA_COMPOSE_CMD`)
- `panel_update.sh` (блоки `# [MIGRATION PHASE: geodata-persistence]`)
- `panel_recover.sh` (блоки `# [MIGRATION PHASE: geodata-persistence]`)
- `tests/unit/test_migration_geodata_compose.py` (unit-тест миграционного скрипта; интеграционную проверку в `test_maint_panel_update.py` при удалении можно упростить до штатного обновления)

*(Примечание: сохранение `working/geodata` в `panel_backup.*` и `_perform_remote_backup` — постоянная функциональность, её удалять не нужно.)*