# Фаза 2: GUI на PySide6, трекер готовності, публікація DDS, часткова збірка — план реалізації

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Замінити Tkinter-GUI (`dev/gui/`) на PySide6-застосунок з компонуванням «фільтри · таблиця · прев'ю», додати трекер `untested/tested/ready` у `texture/readiness.json`, публікацію DDS при позначенні `ready`, приймання файлів від художників, паркування `~mods` для тесту і часткову збірку (`--partial`, лише `ready`-текстури).

**Architecture:** Уся логіка — у модулях без Qt: спільні для збірки й GUI (`dev/tools/dds_l10n/readiness.py`, розширений `texture_cache.py`), розширений оркестратор `dev/tools/build/build_mod.py`, і ядро GUI `dev/gui/core/` (каталог, налаштування, паркування, приймання файлів, запуск задач). Qt-шар `dev/gui/ui/` лише показує дані й викликає ядро; збірки запускаються через `QProcess` (оркестратор з `--json-events`, тестова збірка — наявний `dev/gui/backend.py`).

**Tech Stack:** Python ≥3.10, PySide6-Essentials (QtWidgets/QtGui/QtCore), Pillow (≥11, <14; DDS-декодування перевірено на всіх 492 DDS репозиторію з Pillow 12.3: BC1/BC3/BC4-5/BC6H/BC7 — успішно), `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-05-native-mods-gui-design.md` (розділ 7 — фаза 2).

## Global Constraints

- Гілка `refactor/gui-pyside6` від `refactor/native-mods-gui` (фаза 1 може злитися в `main` окремо після M3).
- НЕ змінювати `xml/`, `dt_xml/`, `translations/`, `crowdin.yml`, `mod/static/`.
- Python ≥3.10; Qt-залежність лише в `dev/gui/ui/` і `dev/gui/app.py`. Модулі `dev/tools/**` і `dev/gui/core/**` не імпортують Qt.
- Залежності GUI: `dev/gui/requirements.txt` = `PySide6-Essentials>=6.7,<7` і `Pillow>=11,<14`.
- Вигляд: стиль Fusion, сіра палітра (лише чорне/біле/сірі, без кольорових акцентів), системний шрифт, світла/темна тема за системою; статуси — текстом, скинуті — жирним. Еталон: артефакт «Макети GUI P3R UA», варіант A монохром.
- Мова інтерфейсу — українська; ідентифікатори, шляхи, коди станів — англійською.
- Статуси: `untested`, `tested`, `ready`. Файл `texture/readiness.json`: ключ — шлях DDS відносно `texture/dds` (`Xrd777/.../X.dds`); запис `{"status","dds_sha256","png_sha256"|null,"by","at","note"}`; ключі відсортовані, `indent=2`, UTF-8, `\n` у кінці; без mtime.
- Стани DDS (коди → підписи): `current` → «актуальний», `stale` → «застарів», `missing` → «немає», `no-png` → «—», `unknown` → «невідомо». (`unknown` додано до специфікації: на свіжому клоні без локального кешу конвертацій не можна чесно сказати «застарів».)
- GUI нічого не комітить у Git.
- Резервні копії перед перезаписом/видаленням робочих файлів: `workspace/backups/<YYYY-MM-DD_HH-mm-ss>/` (`docs/BACKUP_AND_RESTORE.md`).
- Паркування: `workspace/parked-mod/<YYYY-MM-DD_HH-mm-ss>/` + `workspace/parked-mod/state.json`; тест встановлюється під релізною назвою `pakchunk999-Ukrainian_P.{pak,utoc,ucas}`.
- Події оркестратора: рядки `@@P3R {json}`; остання подія `error`/`done` — авторитетна.
- Збірка ≠ перевірка в грі.
- Git на пристрої: `. $HOME/sdd/git-id.sh` перед комітом; рядки атрибуції в кожному коміті.

## Review Focus

1. GUI закрили/вбили посеред паркування (частина файлів уже в паркінгу) — після перезапуску банер і «Повернути» відновлюють `~mods` повністю, без втрат (Task 6).
2. `~mods` на іншій файловій системі, ніж репозиторій (гра на окремому диску) — переміщення копіюванням з перевіркою SHA-256 і лише потім видаленням (Task 6).
3. Файл від художника з іншою назвою (`T_UI_Battle_02_texture (1).png`, інший регістр) — не зіставляється мовчки з чужим рядком; потрапляє в «незіставлені» / ручний вибір (Task 7).
4. PNG змінили після `ready` — статус стає `untested` з позначкою «було ready», часткова збірка цю текстуру не включає (Task 1, Task 3).
5. Свіжий клон без `workspace/texture-dds-cache` — стан DDS «невідомо», а не «застарів»; часткова збірка не блокується через `unknown` (Task 2, Task 3).

---

### Task 0: Гілка

- [ ] **Step 1:** `git switch -c refactor/gui-pyside6 refactor/native-mods-gui` — Expected: нова гілка.
- [ ] **Step 2: Commit** цей план: `git add docs/superpowers/plans/2026-12-05-phase2-pyside6-gui.md && git commit -m "docs: phase 2 plan"`.

---

### Task 1: Трекер готовності `readiness.py` і міграція

**Files:**
- Create: `dev/tools/dds_l10n/readiness.py`, `texture/readiness.json` (міграцією)
- Delete: `texture/approved.json`, `dev/tools/dds_l10n/texture_approval.py`
- Modify: `dev/tools/dds_l10n/texture_cache.py` (`precompile` використовує `readiness.is_ready` замість `texture_approval.approved`), `dev/gui/backend.py`/`dev/gui/texture_catalog.py` лише якщо імпортують `texture_approval` (замінити на readiness), `tests/test_texture_cache.py` (approved → ready)
- Test: `tests/test_readiness.py`

**Interfaces:**
- Produces (у `readiness.py`):
  - `READINESS = 'texture/readiness.json'`, `LEGACY = 'texture/approved.json'`, `STATUSES = ('untested','tested','ready')`
  - `@dataclass(frozen=True) Record(status: str, dds_sha256: str, png_sha256: str | None, by: str, at: str, note: str = '')`
  - `@dataclass(frozen=True) Effective(status: str, previous: str | None, record: Record | None)`
  - `digest(path: Path) -> str` — SHA-256, мемоізований за `(resolved path, st_size, st_mtime_ns)`.
  - `load(root: Path) -> dict[str, Record]` — читає `READINESS`; якщо його немає, а `LEGACY` є — повертає міграцію в пам'яті (кожен запис → `ready`, `by='migrated'`, `at` = сьогодні `YYYY-MM-DD`); пошкоджений JSON → `ValueError` з українським повідомленням (не тихо `{}`).
  - `save(root: Path, records: dict[str, Record]) -> None` — атомарно (tmp + `os.replace`), формат з Global Constraints; поле `note` пишеться завжди.
  - `migrate(root: Path) -> int` — записує `READINESS` з `LEGACY` (як `load`), видаляє `LEGACY`; якщо `READINESS` уже є — `FileExistsError`.
  - `effective(root: Path, rel: str, records: dict[str, Record]) -> Effective` — немає запису → `untested, previous=None`; DDS відсутній або хеш DDS ≠ запис, або PNG існує і (`png_sha256` None або хеш ≠) → `untested, previous=record.status`; інакше статус запису. (Видалений PNG не скидає статус — як у старому `approved()`.)
  - `is_ready(root, rel, records) -> bool` = `effective(...).status == 'ready'`.
  - `mark(root, rels: list[str], status: str, *, by: str, note: str = '') -> int` — `status ∈ {'tested','ready'}`; валідує всі `rel` (відносні, `.dds`, без `..`, DDS існує) до запису; хеші поточних файлів; `at` = локальна дата-час ISO без мікросекунд.
  - `clear(root, rels) -> int` — видаляє записи (повертає скільки).
  - `current_user(root) -> str` — `git config user.name` у `root`, інакше `getpass.getuser()`.
  - CLI: `python3 dev/tools/dds_l10n/readiness.py migrate`.

- [ ] **Step 1: Write the failing tests**

```python
def test_migrates_legacy_records_as_ready(self):   # approved.json з 2 записами → load(): 2 Record(status='ready', by='migrated')
def test_migrate_writes_file_and_removes_legacy(self):   # формат: sorted keys, indent 2, '\n' у кінці; LEGACY зник
def test_png_change_resets_with_previous(self):
    mark(root, ['A/T.dds'], 'ready', by='x'); (root/'texture/png/A/T.png').write_bytes(b'new')
    self.assertEqual(effective(root,'A/T.dds',load(root)), Effective('untested','ready',ANY))
def test_dds_change_resets(self): ...
def test_removed_png_keeps_status(self): ...
def test_png_added_after_mark_without_png_resets(self): ...
def test_mark_validates_whole_selection_first(self):   # один rel відсутній → FileNotFoundError, файл не змінено
def test_mark_rejects_untested_and_bad_paths(self):   # status='untested' → ValueError; '../x.dds' → ValueError
def test_corrupt_json_raises(self): ...
def test_precompile_skips_ready_dds(self):   # у tests/test_texture_cache.py, замість approved
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_readiness tests.test_texture_cache -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `readiness.py`; замінити імпорти `texture_approval` (grep по репозиторію); видалити `texture_approval.py`.
- [ ] **Step 4: Migrate the real file:** `python3 dev/tools/dds_l10n/readiness.py migrate` — Expected: `texture/readiness.json` з 11 записами `ready`, `texture/approved.json` видалено. Перевірити `git diff --stat`.
- [ ] **Step 5: Run** повний набір — Expected: PASS (відомі VM-помилки: тести, що потребують `dotnet`).
- [ ] **Step 6: Commit** `feat(textures): readiness tracker with hash-bound statuses; migrate approved.json`

---

### Task 2: Стан DDS і публікація (`texture_cache.py`)

**Files:**
- Modify: `dev/tools/dds_l10n/texture_cache.py`
- Test: `tests/test_texture_cache.py`

**Interfaces:**
- Consumes: `readiness.load/is_ready/Record` (Task 1).
- Produces:
  - `cache_key(root, png, relative, *, allow_resize=False) -> tuple[str, dict]` — винесено з `convert` (поведінка `convert` не змінюється).
  - `lookup(root, png, relative) -> Path | None` — шлях до кешованого DDS, якщо metadata збігається з `cache_key` і `dds_sha256` файлу; без конвертації.
  - `dds_state(root, relative: str, records: dict | None = None) -> str` — коди з Global Constraints. Алгоритм: немає `texture/png/<rel>.png` → `no-png`; немає `texture/dds/<rel>` → `missing`; `lookup` знайшов → `current` якщо `digest(dds)==digest(cached)` інакше `stale`; інакше запис у `workspace/texture-publications.json`: `png_sha256==digest(png)` і `dds_sha256==digest(dds)` → `current`, `dds_sha256==digest(dds)` але PNG інший → `stale`; інакше запис readiness з обома збіжними хешами → `current`; інакше `unknown`.
  - `publish(root, relatives: list[str], *, log=print) -> dict` — для кожного `.dds`-rel з PNG: `convert` (кеш), атомарна заміна `texture/dds/<rel>` лише якщо байти відрізняються, запис у `workspace/texture-publications.json` (як у нинішньому `precompile`); повертає `{'updated': n, 'unchanged': m}`; помилка конвертації → виняток, DDS не змінено.
  - `precompile(root, selected=None)` — тепер: обрані PNG мінус `is_ready` → `publish`. Вивід `PNG_PRECOMPILE_DONE: …` зберегти (GUI/тести на нього спираються).

- [ ] **Step 1: Write the failing tests** (конвертацію підмінювати `patch.object(texture_cache,'convert', ...)`, що пише детерміновані байти в кеш з metadata)

```python
def test_state_no_png_missing_current_stale(self): ...   # 4 кейси через publish + зміну PNG
def test_state_unknown_without_cache_or_records(self):   # PNG і DDS є, кешу/публікацій немає → 'unknown'
def test_state_current_from_readiness_on_fresh_clone(self):   # лише readiness-запис з обома хешами → 'current'
def test_publish_failure_keeps_old_dds(self):
def test_publish_unchanged_keeps_mtime(self):
def test_precompile_output_line_unchanged(self):
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_texture_cache -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(textures): DDS state and explicit publish from the conversion cache`

---

### Task 3: Оркестратор — підсумок текстур, застарілі DDS, `--partial`

**Files:**
- Modify: `dev/tools/build/build_mod.py`
- Test: `tests/test_build_orchestrator.py`

**Interfaces:**
- Consumes: `readiness.load/effective/is_ready`, `texture_cache.dds_state` (через `sys.path` до `dev/tools/dds_l10n`).
- Produces:
  - `texture_summary(root) -> dict` — `{'total': n, 'ready': a, 'tested': b, 'untested': c, 'stale': [rel...]}` по всіх `texture/dds/**/*.dds`.
  - `stage_partial_dds(root, out: Path) -> tuple[list[str], list[str]]` — стирає `out` (лише всередині `root/build`), копіює `ready` DDS зі збереженням шляху; повертає `(included, skipped)`; `included` порожній → `BuildFailed('Немає жодної ready-текстури: часткова збірка не має сенсу')`.
  - `validate_inputs(root, dds_dir=None)` — перевірка наявності текстур бере `dds_dir`, якщо його задано (виправлення відкладеного зауваження фази 1).
  - CLI: `--partial` (взаємовиключний з `--convert-png`; argparse-помилка). У режимі `--partial`: `dds_dir = build/partial-dds`, `stage_partial_dds` перед стадіями, PNG→DDS не виконується; після `verify_package` записати `<dist>/reports/partial-textures.json` = `{"included": [...], "skipped": [...]}` (відсортовано).
  - Обидва режими: перед стадіями друкувати підсумок (`Текстури: N (ready a, tested b, untested c)`), а для `stale` — попередження зі списком (повний режим) / нічого (частковий: stale не потрапляють, бо не `ready`). Подія `{"event":"textures","mode":"full"|"partial","total":…,"ready":…,"tested":…,"untested":…,"stale":[…]}` до першої `stage`.
  - Наприкінці часткової збірки: `Включено ready-текстур: N, пропущено: M`.

- [ ] **Step 1: Write the failing tests** (фікстура Task 4 фази 1; readiness-записи створювати через `readiness.mark`)

```python
def test_partial_includes_only_ready(self):   # 2 DDS, 1 ready → stub repack_dds отримує dds_dir з 1 файлом; partial-textures.json
def test_partial_without_ready_fails_before_stages(self):
def test_partial_excludes_reset_ready(self):   # PNG змінено після ready → не включено
def test_partial_rejects_convert_png(self):
def test_textures_event_precedes_first_stage(self):
def test_full_build_warns_about_stale(self):   # dds_state patched/real → 'застарів' у stdout
def test_validate_inputs_uses_custom_dds_dir(self):
def test_partial_not_blocked_by_unknown_dds_state(self):   # ready-текстура з dds_state 'unknown' (без кешу) включається
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_build_orchestrator -v` — Expected: нові FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(build): partial texture build and readiness summary`

---

### Task 4: Ядро GUI — каталог і фільтри (`dev/gui/core/catalog.py`)

**Files:**
- Create: `dev/gui/core/__init__.py`, `dev/gui/core/catalog.py`
- Delete (у Task 12): `dev/gui/texture_catalog.py`
- Test: `tests/test_gui_catalog.py`

**Interfaces:**
- Consumes: `readiness.load/effective`, `texture_cache.dds_state`.
- Produces:
  - `@dataclass TextureRow(rel: str, folder: str, fmt: str, size: tuple[int,int] | None, source: str, dds_state: str, status: str, previous: str | None, by: str, at: str, note: str, png: Path | None, dds: Path | None, override: Path | None)`; `rel` — `.dds`-шлях; `source ∈ {'PNG','DDS','override'}` (у тесті пріоритет: override > PNG > DDS, як у нинішньому тесті текстур).
  - `build_catalog(root: Path, overrides: dict[str, Path] | None = None) -> list[TextureRow]` — множина = DDS з `texture/dds` ∪ PNG з `texture/png`, для яких існує шаблон `dev/tools/dds_l10n/source/<rel>.uasset` (як `backend.textures`); `fmt` — назва формату з заголовка DDS (DXGI або FourCC: `BC1`, `BC3`, `BC4`, `BC5`, `BC6H`, `BC7`, …; `—`, якщо DDS немає); `size` з заголовка (Pillow `Image.open` без `load`).
  - `@dataclass FilterSpec(search: str = '', statuses: frozenset = frozenset(STATUSES), only_reset: bool = False, sources: frozenset = frozenset({'PNG','DDS','override'}), dds_states: frozenset = frozenset(все), folder: str = '')`
  - `apply(rows, spec) -> list[TextureRow]` — пошук без урахування регістру по `rel`; `folder` — префікс.
  - `folder_counts(rows) -> dict[str, int]` — лічильники для всіх префіксів (`Xrd777`, `Xrd777/UI`, …).

- [ ] **Step 1: Write the failing tests**

```python
def test_union_of_dds_and_png_with_templates(self): ...   # PNG без шаблону — не потрапляє
def test_source_priority_and_override(self): ...
def test_format_and_size_from_header(self):   # згенерувати DDS через Pillow або мінімальний заголовок BC7 (DX10) → fmt 'BC7', size
def test_filters_combine(self):   # статус + лише скинуті + пошук + папка
def test_folder_counts(self): ...
def test_catalog_of_real_repo_has_492_rows(self):   # skipUnless(ROOT/'texture/dds' exists); len(...) >= 492
```

- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(gui-core): texture catalog and filters`

---

### Task 5: Ядро GUI — налаштування (`dev/gui/core/settings.py`)

**Files:**
- Create: `dev/gui/core/settings.py`
- Test: `tests/test_gui_settings.py`

**Interfaces:**
- Consumes: `dev/tools/build/localenv.load_settings`, `parse_env_file`.
- Produces:
  - `KEYS = ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')`
  - `read(root, environ=None) -> dict[str, str]` — `load_settings`; `MODS_DIR` за замовчуванням `<GAME_PAKS>/~mods`.
  - `write(root, updates: dict[str, str]) -> None` — оновлює/додає рядки `KEY="value"` у `config.local.env`, зберігаючи коментарі, порядок і невідомі ключі; значення з `"` або переводом рядка → `ValueError`; атомарно; створює файл, якщо його немає.
  - `import_legacy(root) -> bool` — якщо є `workspace/gui-settings.json` (ключі `game_paks`, `retoc`, `font_pak`) — записати лише ті ключі, яких ще немає у `config.local.env`, перейменувати файл на `gui-settings.json.imported`; повертає, чи було імпортовано.
  - `validate(values: dict[str, str]) -> dict[str, tuple[bool, str]]` — `GAME_PAKS`: тека з `pakchunk*.utoc`; `RETOC`: файл (на posix — виконуваний); `FONT_PAK`: файл; `MODS_DIR`: тека існує (інакше `(False, 'не існує')`). Порожнє значення — `(False, 'не задано')`.

- [ ] **Step 1: Write the failing tests** — збереження коментарів і невідомих ключів; оновлення наявного ключа на місці; відмова для `"`; імпорт лише відсутніх ключів і перейменування; кожна причина валідації; `MODS_DIR` за замовчуванням.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui-core): config.local.env settings with validation and legacy import`

---

### Task 6: Ядро GUI — паркування `~mods` і встановлення (`dev/gui/core/parking.py`)

**Files:**
- Create: `dev/gui/core/parking.py`
- Test: `tests/test_gui_parking.py`

**Interfaces:**
- Produces:
  - `MOD_NAMES = tuple(f'pakchunk999-Ukrainian_P.{e}' for e in ('pak','utoc','ucas'))`
  - `state(root) -> dict | None` — вміст `workspace/parked-mod/state.json` або `None`.
  - `mods_listing(mods_dir) -> list[str]` — відносні шляхи всіх файлів у `~mods` (рекурсивно).
  - `install_test(root, mods_dir: Path, mod_dir: Path) -> dict` — `mod_dir` містить рівно `MOD_NAMES`; якщо `state()` не `None` → `RuntimeError('Тест уже встановлено…')`. Порядок, кожен крок фіксується в `state.json` атомарно до наступного: (1) state `{"phase":"parking","mods_dir","park_dir","parked":[{"rel","sha256"}…],"test":[]}`; (2) переміщення кожного файлу в `park_dir` (`os.replace`, а при `OSError errno.EXDEV` — копія → перевірка SHA-256 → видалення джерела); (3) копіювання трьох тестових файлів у `mods_dir`, запис їхніх SHA-256 у `test`; (4) `phase:"installed"`.
  - `remove_test(root) -> None` — видаляє з `mods_dir` лише файли з `test`, чий SHA-256 збігається (інакше `RuntimeError` зі списком і нічого не змінює); повертає запарковані файли (той самий EXDEV-шлях, перевірка SHA-256); видаляє `park_dir` і `state.json`. Працює і з `phase:"parking"` (відновлення після збою: повертає вже переміщені, решта ще на місці).
  - `install_full(root, mods_dir, mod_dir) -> Path` — відмова, якщо `state()` не `None`; копія наявних файлів `~mods` у `workspace/backups/<YYYY-MM-DD_HH-mm-ss>/mods/`; заміна `MOD_NAMES`; повертає теку бекапу.

- [ ] **Step 1: Write the failing tests**

```python
def test_install_and_remove_roundtrip_restores_exact_bytes(self): ...
def test_install_refuses_when_already_parked(self): ...
def test_remove_refuses_if_test_file_changed(self): ...   # змінений тестовий файл → RuntimeError, ~mods і паркінг без змін
def test_recovery_from_crash_mid_parking(self):   # state phase=parking, 1 з 2 файлів уже в park_dir → remove_test повертає обидва
def test_cross_device_move_copies_verifies_then_deletes(self):   # patch os.replace, щоб кидав OSError(EXDEV)
def test_empty_mods_dir_parks_nothing(self): ...
def test_install_full_backs_up_and_refuses_while_parked(self): ...
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui-core): crash-safe ~mods parking and installation`

---

### Task 7: Ядро GUI — приймання файлів від художників (`dev/gui/core/intake.py`)

**Files:**
- Create: `dev/gui/core/intake.py`
- Test: `tests/test_gui_intake.py`

**Interfaces:**
- Consumes: `TextureRow` (Task 4).
- Produces:
  - `@dataclass MatchResult(matched: dict[Path, str], ambiguous: dict[Path, list[str]], unmatched: list[Path])`
  - `match(paths: list[Path], rows: list[TextureRow]) -> MatchResult` — лише `.png`/`.dds`; зіставлення за **точним** stem (без урахування регістру) з stem `rel`; кілька рядків з однаковим stem → `ambiguous`; нічого → `unmatched` (жодних нечітких збігів).
  - `size_warning(path: Path, row: TextureRow) -> str | None` — розмір зображення ≠ `row.size` → текст попередження; `None`, якщо збігається або розмір рядка невідомий.
  - `save_to_repo(root, rel: str, src: Path) -> Path` — `.png` → `texture/png/<rel без .dds>.png`, `.dds` → `texture/dds/<rel>`; якщо ціль існує і відрізняється — копія в `workspace/backups/<YYYY-MM-DD_HH-mm-ss>/texture/...` перед заміною; атомарний запис; повертає ціль.

- [ ] **Step 1: Write the failing tests** — точний збіг; регістр; `T (1).png` → unmatched; дублікат stem → ambiguous; попередження розміру; бекап при заміні; відмова для `.psd`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui-core): artist file intake with exact matching and backups`

---

### Task 8: Ядро GUI — задачі й події (`dev/gui/core/jobs.py`)

**Files:**
- Create: `dev/gui/core/jobs.py`
- Test: `tests/test_gui_jobs.py`

**Interfaces:**
- Produces:
  - `EVENT_PREFIX = '@@P3R '`; `parse_line(line: str) -> dict | None` — JSON-подія або `None` (звичайний рядок журналу); пошкоджений JSON після префікса → `None`.
  - `full_build_command(root, *, partial: bool, convert_png: bool) -> list[str]` — `[sys.executable, '-u', <root>/dev/tools/build/build_mod.py, '--json-events', '--partial'|('--convert-png'|'--skip-png')]`.
  - `texture_test_command(root, settings: dict, textures: dict[str, Path], allow_resize: bool) -> tuple[list[str], Path]` — пише job-файл у `build/gui-jobs/<час>.json` у форматі, який читає `dev/gui/backend.py` (`mode='textures'`, `retoc`, `game_paks`, `font_pak`, `textures`, `allow_texture_resize`); повертає `[sys.executable,'-u',<root>/dev/gui/backend.py,<job>]` і шлях job.
  - `uncommitted_textures(root) -> list[str] | None` — `git status --porcelain -- texture/` (шляхи); `None`, якщо git недоступний.
  - `latest_mod_dir(root) -> Path | None` — найновіша `dist/<час>/mod` без `.pending`.

- [ ] **Step 1–4:** тести для кожної функції (job-файл читається `backend.preflight` без помилки формату — patch шляхів); FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui-core): build commands, event parsing, git status`

---

### Task 9: Qt-каркас: вікно, налаштування, журнал, паркування

**Files:**
- Replace: `dev/gui/app.py` — Tkinter-версію одразу замінює Qt-точка входу (`main() -> int`; `build_gui.sh/.bat` уже запускають `app.py`); проміжний стан гілки з неповним GUI допустимий до Task 11
- Create: `dev/gui/ui/__init__.py`, `dev/gui/ui/main_window.py`, `dev/gui/ui/settings_tab.py`, `dev/gui/ui/runner.py`, `dev/gui/ui/style.py`
- Test: `tests/test_gui_qt.py` (усі тести `skipUnless(qt_available())`; `qt_available()` у `tests/qt_support.py` — імпорт PySide6 і `QApplication` з `QT_QPA_PLATFORM=offscreen`)

**Interfaces:**
- Consumes: `core.settings`, `core.parking`, `core.jobs`.
- Produces:
  - `style.apply(app: QApplication) -> None` — Fusion + сіра палітра (світла/темна за `QStyleHints.colorScheme()`).
  - `runner.Runner(QObject)` — `start(argv: list[str], cwd: Path, env: dict | None)`, `cancel()` (terminate → 10 с → kill), сигнали `line(str)`, `event(dict)`, `finished(int)`; парсинг через `jobs.parse_line`; UTF-8.
  - `MainWindow(QMainWindow)` — вкладки «Тест текстур» / «Повна збірка» / «Налаштування»; нижня панель: прогрес, згортальний журнал (`QPlainTextEdit`, лише читання); банер паркування (показується, коли `parking.state(root)` не `None`, кнопка «Прибрати тест і повернути»); рядок стану: кількість текстур, ✓/✗ шляхів, «Незакомічені зміни текстур: N» (клік — список).
  - `SettingsTab` — поля `GAME_PAKS`, `RETOC`, `FONT_PAK`, `MODS_DIR` з «…» (вибір), ✓/✗ і причиною з `settings.validate`; «Створити» для відсутнього `MODS_DIR`; «Зберегти» → `settings.write`; при старті — `settings.import_legacy`.

- [ ] **Step 1: Tests** — вікно створюється; 3 вкладки з українськими назвами; банер видно при наявному `state.json`; Runner передає рядки й події (запуск `python -c` з `print('@@P3R {...}')`); налаштування зберігаються у тимчасовий `config.local.env`.
- [ ] **Step 2–4:** FAIL (або skip без Qt — тоді доказ RED/GREEN на машині з Qt чи в CI) → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui): PySide6 main window, settings tab, runner, parking banner`

---

### Task 10: Qt — вкладка «Тест текстур»

**Files:**
- Create: `dev/gui/ui/texture_tab.py`, `dev/gui/ui/texture_model.py`, `dev/gui/ui/preview.py`, `dev/gui/ui/intake_dialog.py`
- Test: `tests/test_gui_qt.py`

**Interfaces:**
- Consumes: `core.catalog`, `core.intake`, `core.jobs`, `core.parking`, `readiness`, `texture_cache.publish`.
- Produces:
  - `TextureModel(QAbstractTableModel)` — колонки: Шлях, Формат, Джерело, DDS, Статус, Позначив; статус `untested (скинуто)` жирним, якщо `previous`; `TextureFilter(QSortFilterProxyModel)` застосовує `catalog.apply`.
  - Ліва панель: пошук, прапорці статусу (з кількостями), «лише скинуті», джерело, стан DDS, дерево папок (`folder_counts`).
  - `Preview` — зображення з масштабуванням (вписати/100%), перемикач PNG / DDS / «оригінал гри» (оригінал = `texture/originals/<rel>`, якщо є); декодування Pillow → `QImage` у фоновому потоці; деталі (розмір, формат, джерело, статус і причина скидання).
  - Дії над вибраними: «Підставити файл…», «Скинути підстановку», «Позначити tested», «Позначити ready…» (діалог примітки → якщо `dds_state ∉ {current, no-png}` — `texture_cache.publish` у фоні, потім `readiness.mark(..., 'ready')`; помилка публікації → статус не змінюється), «Опублікувати DDS», «Відкрити в теці».
  - Приймання: «Додати файли…» і drag-and-drop → `intake.match` → діалог зіставлення (неоднозначні/незіставлені — ручний вибір рядка; попередження розміру) → підстановки; «Зберегти в репозиторій» → `intake.save_to_repo`.
  - Низ: «Зібрати тест (N)» (`jobs.texture_test_command` через Runner; прапорець «дозволити зміну розміру»), «Встановити в гру» (список файлів `~mods` у підтвердженні → `parking.install_test` з `jobs.latest_mod_dir`), «Прибрати тест», «Відкрити результат».
  - Оновлення каталогу після кожної дії і за кнопкою «Оновити».

- [ ] **Step 1: Tests** — модель показує рядки фікстури; фільтр статусу; «Позначити tested» змінює readiness-файл; «ready» з застарілим DDS викликає publish (patch) перед mark; помилка publish не змінює статус; зіставлення файлу через `match` додає підстановку.
- [ ] **Step 2–4:** FAIL/skip → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui): texture test tab with filters, preview, readiness and intake`

---

### Task 11: Qt — вкладка «Повна збірка»

**Files:**
- Create: `dev/gui/ui/build_tab.py`
- Test: `tests/test_gui_qt.py`

**Interfaces:**
- Consumes: `core.jobs.full_build_command`, події оркестратора (`textures`, `stage`, `stage-done`, `error`, `done`), `core.parking.install_full`.
- Produces: перемикач «Повна» / «Часткова (лише ready-текстури)»; прапорець «Оновити DDS із PNG» (недоступний у частковому режимі); список етапів зі станом (очікує / ▸ / ✓ / ✗) з подій; блок «Текстури в моді» з події `textures` (і список застарілих); «Зібрати мод», «Скасувати», «Встановити в гру…» (підтвердження зі шляхом бекапу → `install_full`; недоступно, поки тест запарковано), «Відкрити dist».

- [ ] **Step 1: Tests** — команда для обох режимів; події змінюють стани етапів; `error` після `stage-done` показує помилку (остання подія авторитетна); кнопка встановлення вимкнена при паркуванні.
- [ ] **Step 2–4:** FAIL/skip → implement → PASS.
- [ ] **Step 5: Commit** `feat(gui): full/partial build tab driven by orchestrator events`

---

### Task 12: Заміна старого GUI, обгортки, CI, документація

**Files:**
- Delete: `dev/gui/texture_catalog.py`, `tests/test_texture_catalog.py` (покриття — `tests/test_gui_catalog.py`)
- Modify: `dev/gui/requirements.txt`, `dev/scripts/linux/build_gui.sh`, `dev/scripts/windows/build_gui.bat`, `dev/scripts/windows/install_gui_dependencies.bat` (перевірка `import PySide6, PIL`), `.github/workflows/ci.yml` (job `tests-and-tools`: `sudo apt-get install -y libegl1 libxkbcommon0 libfontconfig1 libdbus-1-3`, `pip install -r dev/gui/requirements.txt`, `QT_QPA_PLATFORM=offscreen` для unit-тестів; Qt-тести в CI не мають пропускатися — `tests/qt_support.py` при `CI` кидає помилку замість skip), `dev/gui/README.md`, `texture/README.md` (readiness.json замість approved.json; статуси; публікація DDS; часткова збірка), `README.md` (запуск GUI, `--partial`)
- Test: `tests/test_build_wrappers.py` (обгортки GUI), `tests/test_repository_layout.py` (немає `texture/approved.json`, немає `tkinter` у `dev/gui/**`)

- [ ] **Step 1: Tests** → FAIL. **Step 2: Implement.** **Step 3:** повний набір → PASS. **Step 4:** `python3 -m py_compile dev/gui/**/*.py`.
- [ ] **Step 5: Commit** `refactor(gui): replace Tkinter app with PySide6; deps, CI, docs`

---

### M4: Ручна перевірка (Tymotei)

- [ ] **Linux:** `pip install -r dev/gui/requirements.txt`, `./dev/scripts/linux/build_gui.sh`; налаштування (✓ для всіх шляхів); тест однієї текстури → «Встановити в гру» (паркування) → гра → «Позначити tested» → «Прибрати тест» (повний мод на місці, хеші збігаються); «Позначити ready» на текстурі зі зміненим PNG (DDS публікується); часткова збірка → гра.
- [ ] **Windows:** `install_gui_dependencies.bat`, `build_gui.bat`; налаштування; тест текстури.
- [ ] **Приймання від художника:** PNG із чату з такою самою назвою → зіставлено; з іншою → ручний вибір.
- [ ] Результат — Obsidian `QA/…-gui.md`.
