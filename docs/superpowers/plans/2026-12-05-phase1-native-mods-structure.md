# Фаза 1: нативний `~mods` і чиста структура — план реалізації

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Прибрати Reloaded-II і закомічений `UnrealEssentials/` з репозиторію, звести повну збірку до одного кросплатформного оркестратора, що збирає `build/staging/` з нуля, і перевірити, що вміст мода не змінився.

**Architecture:** Новий пакет `dev/tools/build/` (шляхи, читання `config.local.env`, staging, аудит, оркестратор). На Linux оркестратор викликає наявні stage-скрипти (`repack_linux.sh`, `repack_dds.sh`, `pack_linux.sh`), що вміють Wine; на Windows викликає `.exe`/`dotnet`/`python` напряму. Усі етапи пишуть у `build/staging` (змінна `P3R_STAGING`). Статичні ресурси — у `mod/static/`. Видалення з Git відбувається лише після ручних перевірок проти `GAME_PAKS`.

**Tech Stack:** Python ≥3.10 (stdlib only), bash, Windows `.bat`, `unittest`, GitHub Actions, `retoc`, .NET 8, Wine.

**Spec:** `docs/superpowers/specs/2026-12-05-native-mods-gui-design.md` (розділ 6 — фаза 1).

## Global Constraints

- НЕ змінювати, не переміщувати, не перейменовувати `xml/`, `dt_xml/`, `translations/`, `crowdin.yml`.
- Не чіпати гілку `l10n_main`. Уся робота — гілка `refactor/native-mods-gui` від `main`.
- Python-код сумісний з 3.10 (без `tomllib`, без `except*`), лише stdlib.
- Повідомлення користувачу — українською (як у наявних скриптах); ідентифікатори, шляхи, команди — англійською.
- Staging: `build/staging/P3R/Content/...`; перевизначення лише через `P3R_STAGING`, і лише всередині `<repo>/build/`.
- Статичні ресурси: `mod/static/P3R/Content/...`.
- Пріоритет налаштувань: змінні оточення > `config.local.env` > значення за замовчуванням з `pack_linux.sh`.
- Назви вихідних файлів не змінюються: `pakchunk999-Ukrainian_P.{pak,utoc,ucas}`; `dev/tools/iostore/{pack_linux,merge_compact,build_outputs}.py` логічно не змінюються.
- Перед перезаписом/видаленням робочих файлів поза Git — копія в `workspace/backups/<YYYY-MM-DD_HH-mm-ss>/` (`docs/BACKUP_AND_RESTORE.md`).
- Збірка ≠ перевірка в грі: жоден крок не позначає «працює в грі» без ручного пункту M3.
- Git на пристрої користувача: перед першою git-командою виконавець запитує дозвіл на видалення для папки репозиторію (`device_request_delete_permission`), інакше git лишає `.lock`-файли.
- Кожен коміт закінчується рядками атрибуції з налаштувань сесії.

## Review Focus

1. Шлях репозиторію з пробілами й кирилицею (реальний: `.../Localization Projects/...`) — оркестратор і stage-скрипти мають працювати; тест-фікстура в Task 4 використовує корінь `project with spaces/Проєкт`.
2. Перервана збірка лишила старий `build/staging` — наступна збірка мусить стерти його повністю, і ніколи не стирати нічого поза `<repo>/build/` чи через symlink (Task 3).
3. `config.local.env` з коментарями, `export`, лапками, CRLF (редагований на Windows) — значення читаються правильно (Task 2).
4. Інструмент завершився з кодом 0, але в журналі `Done: 3 errors` / `ERROR:` — етап має впасти, як зараз у `build_mod.sh` (Task 4).
5. `mod/static/` відсутній (свіжий клон до міграції або помилка) — збірка зупиняється з поясненням, а не мовчки пакує без шрифтового `CompositeFont` (Task 3).

---

### Task 0: Гілка та специфікація

**Files:**
- Commit: `docs/superpowers/specs/2026-12-05-native-mods-gui-design.md`, цей план

- [ ] **Step 1: Запитати дозвіл на видалення для папки репозиторію** (див. Global Constraints).
- [ ] **Step 2: Створити гілку**

Run: `git fetch origin && git switch -c refactor/native-mods-gui origin/main`
Expected: `Switched to a new branch 'refactor/native-mods-gui'`. Незакомічені зміни (зокрема `D skills/ukrainian-translation/SKILL.md`) — не комітити в цю гілку; якщо `switch` відмовляє, `git stash` і повідомити користувача.

- [ ] **Step 3: Зберегти хеш-знімок захищених шляхів**

Run: `mkdir -p workspace/audit && git ls-files -s xml dt_xml translations crowdin.yml | sha256sum > workspace/audit/protected-before.sha256`
Expected: файл створено (використовується в M3).

- [ ] **Step 4: Commit**

```bash
git add docs/superpowers/specs/2026-12-05-native-mods-gui-design.md docs/superpowers/plans/2026-12-05-phase1-native-mods-structure.md
git commit -m "docs: design and phase 1 plan for native ~mods restructuring"
```

---

### Task 1: Шляхи й налаштування (`paths.py`, `localenv.py`)

**Files:**
- Create: `dev/tools/build/__init__.py` (порожній), `dev/tools/build/paths.py`, `dev/tools/build/localenv.py`
- Test: `tests/test_build_localenv.py`

**Interfaces:**
- Produces:
  - `paths.ROOT: Path` (корінь репозиторію: `Path(__file__).resolve().parents[3]`)
  - `paths.BUILD_ROOT = ROOT/'build'`, `paths.STATIC = ROOT/'mod/static'`
  - `paths.staging_dir(environ: Mapping[str, str] | None = None, root: Path = ROOT) -> Path` — `environ['P3R_STAGING']` або `root/'build/staging'`; `ValueError`, якщо результат не всередині `root/'build'` (після `resolve()`).
  - `localenv.DEFAULTS: dict[str, str]` — ключі `RETOC`, `GAME_PAKS`, `FONT_PAK` зі значеннями з `dev/scripts/linux/pack_linux.sh` (`RETOC=<root>/dev/tools/iostore/bin/retoc`, `GAME_PAKS=$HOME/.var/app/com.valvesoftware.Steam/data/Steam/steamapps/common/P3R/P3R/Content/Paks`, `FONT_PAK=<root>/dev/tools/iostore/fonts.pak`); на Windows `RETOC` за замовчуванням `<root>\dev\tools\iostore\bin\retoc.exe`.
  - `localenv.parse_env_file(text: str) -> dict[str, str]`
  - `localenv.load_settings(root: Path, environ: Mapping[str, str]) -> dict[str, str]` — DEFAULTS < `root/'config.local.env'` < environ (лише ключі, присутні у файлі/DEFAULTS або з префіксом `P3R_`).

- [ ] **Step 1: Write the failing tests**

```python
class LocalEnv(unittest.TestCase):
    def test_parses_comments_quotes_export_and_crlf(self):
        text = '# c\r\nexport RETOC="/a b/retoc"\r\nGAME_PAKS=\'/g\'\r\n# FONT_PAK=/no\r\nP3R_PACK_TIMEOUT=900 # tail\r\n'
        self.assertEqual(parse_env_file(text), {'RETOC': '/a b/retoc', 'GAME_PAKS': '/g', 'P3R_PACK_TIMEOUT': '900'})
    def test_precedence_env_over_file_over_defaults(self):
        # tmp root with config.local.env: RETOC=/file ; environ RETOC=/env, FONT_PAK absent
        s = load_settings(root, {'RETOC': '/env'})
        self.assertEqual(s['RETOC'], '/env'); self.assertEqual(s['GAME_PAKS'], '/file-g')
        self.assertEqual(s['FONT_PAK'], str(root/'dev/tools/iostore/fonts.pak'))
    def test_missing_file_gives_defaults(self): ...
    def test_staging_override_must_stay_inside_build(self):
        with self.assertRaises(ValueError): staging_dir({'P3R_STAGING': '/tmp/x'}, root)
        with self.assertRaises(ValueError): staging_dir({'P3R_STAGING': str(root/'build/../mod')}, root)
        self.assertEqual(staging_dir({}, root), root/'build/staging')
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_build_localenv -v` — Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** `paths.py` і `localenv.py`. Парсер: рядок за рядком, `strip('\r\n')`, пропуск порожніх і `#`, опційний префікс `export `, `KEY=value`; знімати одну пару лапок `"`/`'`; для незакавиченого значення відрізати ` #...`. Без підстановки `$VAR`.
- [ ] **Step 4: Run** той самий тест — Expected: PASS.
- [ ] **Step 5: Commit** `feat(build): add repository paths and config.local.env loader`

---

### Task 2: Аудит ресурсів і порівняння збірок (`audit.py`, `compare_builds.py`)

**Files:**
- Create: `dev/tools/build/audit.py`, `dev/tools/build/compare_builds.py`
- Test: `tests/test_build_audit.py`

**Interfaces:**
- Consumes: `paths.ROOT`, `localenv.load_settings`
- Produces:
  - `@dataclass(frozen=True) AssetRow(path: str, culture: str, category: str, size: int)`; `path` відносно `<source>/P3R/Content`, `culture` — `'base'` або назва культури.
  - `audit.classify(root: Path, source: Path) -> list[AssetRow]` — категорії рівно: `'gen-bmd'`, `'gen-dt'`, `'gen-dds'`, `'gen-pack'`, `'vanilla-template'`, `'font-duplicate'`, `'unknown'`. Правила — як у таблиці §4 специфікації: BMD = `L10N/en/<rel>` для `translations/uk/xml/<rel>.xml`; DT = `L10N/en/<rel>` для `translations/uk/dt_xml/<категорія>/<rel>.xml`; DDS = `<rel>` і `L10N/en/<rel>` для `texture/{dds,png}/<rel>.{dds,png}`, якщо існує шаблон `dev/tools/dds_l10n/source/<rel>.uasset` (включно з `.ubulk` поруч); pack = `L10N/en/Xrd777/UI/Message/Layout/DT_UILayout_MsgProcWindowSIMPLE.uasset` і `{Xrd777,Astrea}/UI/Tables/SaveDataLocalize/*`; `vanilla-template` = байт-у-байт з тим самим хвостом у `dev/tools/dds_l10n/source`, `dev/tools/dt/source`, `dev/tools/dt/save-localize-source`; `font-duplicate` = байт-у-байт з `dev/tools/iostore/font-reference/<P3R/Content/...>`; решта — `'unknown'` (включно з усіма не-`en` культурами).
  - `audit.parse_retoc_listing(text: str) -> dict[str, str]` — `casefold(шлях без '../../../')` → `sha1` (перші 40 символів поля хешу); формат рядка як у `pack_linux.py:174-182` (5 полів, `split(maxsplit=4)`).
  - `audit.compare_with_game(source: Path, rows: list[AssetRow], game_hashes: dict[str, str]) -> list[tuple[str, str]]` — для кожного рядка не-`gen-*` вердикт `'identical'` | `'modified'` | `'missing-in-game'`; ключ гри — `'p3r/content/' + path`, casefold; порівняння `hashlib.sha1(bytes).hexdigest()` як у `pack_linux.py:188`.
  - `audit.populate_static(source: Path, verdicts: list[tuple[str, str]], static: Path) -> list[str]` — копіює `modified` і `missing-in-game` у `static/P3R/Content/<path>` (`shutil.copy2`), повертає список; `FileExistsError`, якщо файл у `static` уже інший.
  - CLI: `python3 dev/tools/build/audit.py inventory --source <dir> --out <csv>`; `... vanilla --source <dir> --out <csv>` (читає `RETOC`, `GAME_PAKS` через `load_settings`; для кожного `pakchunk*.utoc` у `GAME_PAKS` запускає `retoc --aes-key <pack_linux.KEY> list --hash --path <toc>` через `dev/tools/iostore/platform_process.run(tool, args, budget, seconds, log)` з `budget = P3R_PACK_MEMORY_MB` (за замовчуванням 1536) × 1024², `seconds = P3R_PACK_TIMEOUT` (900), журнал `workspace/audit/retoc-list-<toc>.log`; ненульовий код → помилка з шляхом журналу); `... populate-static --source <dir> --report <csv>`.
  - `compare_builds.compare(old: Path, new: Path) -> list[str]` — `old`/`new` = каталоги `dist/<час>/reports`; порівнює множини `(input_path, sha256)` з `replacements.json`, множини з `unchanged-assets.json` і `excluded-assets.json`; повертає людиночитні розбіжності (порожній список = ідентично). CLI: `python3 dev/tools/build/compare_builds.py <old-reports> <new-reports>`, код 1 при розбіжностях.

- [ ] **Step 1: Write the failing tests** (фікстура: мінімальне дерево репозиторію в tmp)

```python
def test_classify_categories(self):
    # translations/uk/xml/A/B.xml, translations/uk/dt_xml/text/A/C.xml,
    # texture/dds/A/T.dds + dev/tools/dds_l10n/source/A/T.uasset,
    # source UE: L10N/en/A/B.uasset, L10N/en/A/C.uasset, A/T.uasset, L10N/en/A/T.uasset,
    # L10N/en/A/V.uasset == dev/tools/dds_l10n/source/A/V.uasset,
    # L10N/de/A/V.uasset (differs), Xrd777/Font/F.ufont == font-reference copy, Xrd777/Font/F_Font.uasset
    cats = {r.path: r.category for r in classify(root, src)}
    self.assertEqual(cats['L10N/en/A/B.uasset'], 'gen-bmd')
    self.assertEqual(cats['L10N/en/A/C.uasset'], 'gen-dt')
    self.assertEqual(cats['A/T.uasset'], 'gen-dds'); self.assertEqual(cats['L10N/en/A/T.uasset'], 'gen-dds')
    self.assertEqual(cats['L10N/en/A/V.uasset'], 'vanilla-template')
    self.assertEqual(cats['L10N/de/A/V.uasset'], 'unknown')
    self.assertEqual(cats['Xrd777/Font/F.ufont'], 'font-duplicate')
    self.assertEqual(cats['Xrd777/Font/F_Font.uasset'], 'unknown')
def test_retoc_listing_and_verdicts(self):
    listing = 'x 00aa02 <sha1-of-de-file>00000000 ExportBundleData ../../../P3R/Content/L10N/de/A/V.uasset\n'
    # verdicts: de -> identical; F_Font -> missing-in-game; change one byte of de -> modified
def test_populate_static_copies_only_modified_and_missing(self): ...
def test_compare_builds_detects_replacement_hash_change(self):
    # two reports dirs; identical -> []; one sha256 differs -> one message containing the path
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_build_audit -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `audit.py`, `compare_builds.py` за Interfaces. Імпорт `KEY` і `run` з `dev/tools/iostore` через `sys.path.insert`.
- [ ] **Step 4: Run** — Expected: PASS. Додатково на реальному репозиторії: `python3 dev/tools/build/audit.py inventory --source UnrealEssentials --out workspace/audit/inventory.csv` — Expected підсумок: `gen-bmd 3022, gen-dds 986, gen-dt 72, gen-pack 1, vanilla-template 131, font-duplicate 2, unknown 196`.
- [ ] **Step 5: Commit** `feat(build): add asset audit, vanilla check and build comparison tools`

---

### Task 3: Підготовка staging (`staging.py`)

**Files:**
- Create: `dev/tools/build/staging.py`
- Test: `tests/test_build_staging.py`

**Interfaces:**
- Consumes: `paths.BUILD_ROOT`, `paths.STATIC`
- Produces: `staging.prepare_staging(staging: Path, static: Path, build_root: Path) -> int` — повністю видаляє `staging` і створює заново, копіює вміст `static` (структура `P3R/Content/...` зберігається), повертає кількість файлів. `ValueError`, якщо `staging` (resolved) не всередині `build_root` (resolved) або сам `staging`/будь-який батько до `build_root` — symlink. `FileNotFoundError` з українським повідомленням `"Немає mod/static: статичні ресурси (шрифт CompositeFont) не будуть у моді"`, якщо `static` не існує.

- [ ] **Step 1: Write the failing tests**

```python
def test_wipes_stale_files_and_copies_static(self):
    (staging/'P3R/Content/old.uasset').write  # stale
    n = prepare_staging(staging, static, build_root)
    self.assertFalse((staging/'P3R/Content/old.uasset').exists())
    self.assertEqual(n, 1); self.assertTrue((staging/'P3R/Content/Xrd777/Font/F_Font.uasset').is_file())
def test_refuses_outside_build_and_symlink(self):
    with self.assertRaises(ValueError): prepare_staging(root/'mod', static, build_root)
    (build_root/'link').symlink_to(root/'elsewhere')
    with self.assertRaises(ValueError): prepare_staging(build_root/'link', static, build_root)
    self.assertTrue((root/'elsewhere/keep.txt').exists())
def test_missing_static_is_an_error(self): ...
def test_path_with_spaces_and_cyrillic(self):  # root = tmp/'project with spaces'/'Проєкт'
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_build_staging -v` — Expected: FAIL.
- [ ] **Step 3: Implement** (`shutil.rmtree` лише після перевірок; `shutil.copytree(static, staging, dirs_exist_ok=True)`).
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(build): add staging preparation with path guards`

---

### Task 4: Оркестратор `build_mod.py`

**Files:**
- Create: `dev/tools/build/build_mod.py`
- Test: `tests/test_build_orchestrator.py` (замінює `tests/test_build_mod_sh.py` — видалити його в Task 6)

**Interfaces:**
- Consumes: Task 1–3.
- Produces:
  - `@dataclass Stage(key: str, title: str, argv: list[str], env: dict[str, str])`
  - `build_mod.plan_stages(root: Path, platform: str, convert_png: bool, staging: Path, dds_dir: Path | None = None) -> list[Stage]` (`dds_dir` за замовчуванням `root/'texture/dds'`; posix передає його аргументом `repack_dds.sh`, nt — змінною `P3R_DDS_INPUT` стадії `dds`; це точка розширення для часткової збірки фази 2); `platform` = `'posix'` | `'nt'`. Ключі по порядку: `['png-precompile'?, 'dt-tool', 'dt', 'bmd', 'dds', 'pack']`. Заголовки — як у `build_mod.sh` (`'1/5 — Збирання DT-інструмента'` … `'5/5 — Пакування мода'`, `'PNG → DDS — Оновлення текстур перед збиранням'`).
    - posix: `dev/scripts/linux/build_dt_tool.sh`; `repack_linux.sh dt <root>/translations/uk/dt_xml --force` з `P3R_DT_TOOL_DLL=<root>/dev/tools/dt/linux/P3RDtTool.dll`; `repack_linux.sh bmd <root>/translations/uk/xml --force`; `repack_dds.sh <root>/texture/dds`; `pack_linux.sh <staging>`; кожна стадія отримує `P3R_STAGING=<staging>`.
    - nt: `dotnet build <root>/dev/instruments/P3RDtTool/P3RDtTool.Linux.csproj -c Release -o <root>/dev/tools/dt/linux --ignore-failed-sources -p:NuGetAudit=false -p:BaseIntermediateOutputPath=<root>/build/dt-tool/obj/`; `dotnet <dll> --batch-import-xml <dt_xml> <root>/dev/tools/dt/source <staging>/P3R/Content/L10N/en --force`; `<root>/dev/tools/bmd/P3RBmdTool.exe --batch-import-xml <xml> <root>/dev/tools/dds_l10n/source <staging>/P3R/Content/L10N/en --force`; `<sys.executable> -u <root>/dev/tools/dds_l10n/repack_dds_all_l10n.py`; `<sys.executable> -u <root>/dev/tools/iostore/pack_linux.py <staging>` з `RETOC/GAME_PAKS/FONT_PAK` з `load_settings` і `RAYON_NUM_THREADS=1`. Жодного `bash`/`wine`.
  - `build_mod.log_error(text: str) -> str | None` — перший рядок, що відповідає `r'\b[1-9][0-9]*\s+errors?\b'` (re.I) або починається з `ERROR:|FAIL:|READ FAIL:|PARSE FAIL:|EXPORT FAIL:` (як у `build_mod.sh`).
  - `build_mod.verify_package(pack_log: str) -> tuple[Path, Path]` — шукає рівно один рядок `Completed: THREE mod files in <dir>`; перевіряє 3 файли `.pak/.ucas/.utoc` і `<dir>/../Persona3ReloadUA.zip` з тими самими 3 іменами; повертає `(mod_dir, zip)`; `RuntimeError` інакше.
  - `build_mod.validate_inputs(root: Path) -> list[str]` — XML-парсинг `translations/uk/{dt_xml,xml}`, наявність `texture/dds|png` зображень і тек `dev/tools/dt/source`, `dev/tools/dds_l10n/source`; повертає помилки.
  - `build_mod.game_running(platform: str) -> bool` — posix `pgrep -ix p3r.exe` (код 0 = працює); nt `tasklist /FI "IMAGENAME eq P3R.exe" /NH` містить `P3R.exe`.
  - `build_mod.main(argv: list[str]) -> int` — прапорці `--convert-png`, `--skip-png`, `--check-only`, `--json-events`. Без прапорця PNG і з TTY — інтерактивний запит як у `build_mod.sh` (1 / 2 або Enter); без TTY — пропуск. Видаляє з оточення `P3R_DIAGNOSTIC_ASSETS_FILE, P3R_EXTRA_EXCLUSIONS_FILE, P3R_EXCLUSIONS_FILE, P3R_INCLUDE_DT_TEXT`. Порядок: game_running → (не check-only) перевірка команд (posix: `python3 dotnet wine winepath timeout prlimit`; nt: `dotnet`) → validate_inputs → (check-only: вихід 0) → `prepare_staging` → стадії. Кожна стадія: stdout+stderr у `build/logs/full-build-<YYYYmmdd-HHMMSS>/<key>.log` і в консоль; ненульовий код або `log_error` → повідомлення `ПОМИЛКА — <title>` + шлях журналу, код ≠ 0, наступні стадії не запускаються. Наприкінці `verify_package(pack log)` і `ГОТОВО: <zip>`.
  - Події `--json-events` (по одному JSON-об'єкту в рядку stdout, з префіксом `@@P3R `): `{"event":"stage","key":..., "index":n, "total":N, "title":...}`, `{"event":"stage-done","key":...}`, `{"event":"error","key":...,"message":...,"log":...}`, `{"event":"done","mod_dir":...,"archive":...}`. Фаза 2 (GUI) спирається на цей формат.

- [ ] **Step 1: Write the failing tests** (перенести підхід `tests/test_build_mod_sh.py`: фікстура-копія `dev/tools/build/*.py` у корінь `tmp/'project with spaces'/'Проєкт'`, stub-скрипти в `dev/scripts/linux/`, fake `dotnet wine winepath timeout prlimit pgrep` у PATH, `mod/static/P3R/Content/x.uasset`)

```python
def test_success_order_and_staging(self):
    r = run_fixture(failure=None, flags=['--skip-png'])
    self.assertEqual(r.returncode, 0); self.assertEqual(order(), ['tool','dt','bmd','dds','pack'])
    self.assertIn('ГОТОВО:', r.stdout)
    # stub pack записує вміст $P3R_STAGING: містить P3R/Content/x.uasset і не містить stale-файл, створений до запуску
def test_nonzero_exit_stops_pipeline(self):   # bmd exit 17 -> returncode != 0, order == ['tool','dt','bmd'], 'ПОМИЛКА — 3/5' in stderr
def test_zero_exit_with_error_summary_fails(self):   # dt prints 'Done: 3 errors'
def test_convert_png_runs_first(self):   # order[0] == 'png'
def test_png_conversion_failure_stops_before_dt(self):
def test_game_running_refuses(self):   # pgrep stub exit 0
def test_diagnostic_env_is_unset(self):   # P3R_DIAGNOSTIC_ASSETS_FILE set in env; stub fails if present
def test_check_only_needs_no_tools_and_touches_nothing(self):   # PATH without wine; returncode 0; build/staging not created
def test_json_events(self):   # '@@P3R {"event":"stage"' lines, last event 'done'
def test_windows_plan_has_no_unix_tools(self):
    st = plan_stages(root, 'nt', False, root/'build/staging')
    self.assertEqual([s.key for s in st], ['dt-tool','dt','bmd','dds','pack'])
    self.assertFalse(any(a in ('bash','wine') or a.endswith('.sh') for s in st for a in s.argv))
    self.assertTrue(st[2].argv[-2].endswith('P3R/Content/L10N/en') or st[2].argv[-2].endswith('P3R\\Content\\L10N\\en'))
def test_custom_dds_dir_reaches_dds_stage(self):
    d = root/'build/partial-dds'
    self.assertIn(str(d), plan_stages(root, 'posix', False, root/'build/staging', d)[3].argv)
    self.assertEqual(plan_stages(root, 'nt', False, root/'build/staging', d)[3].env['P3R_DDS_INPUT'], str(d))
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_build_orchestrator -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `build_mod.py` за Interfaces. `subprocess.Popen` з `stdout=PIPE, stderr=STDOUT, text=True, encoding='utf-8', errors='replace'`, порядкове читання з одночасним записом у журнал і консоль. На `nt` стадія `dds` отримує `P3R_STAGING`, `PYTHONIOENCODING=utf-8`.
- [ ] **Step 4: Run** — Expected: PASS (усі тести, включно з кириличним шляхом).
- [ ] **Step 5: Commit** `feat(build): add cross-platform full build orchestrator`

---

### Task 5: Stage-скрипти пишуть у `build/staging`

**Files:**
- Modify: `dev/scripts/linux/repack_linux.sh` (рядки з `out="$root/UnrealEssentials/...`), `dev/scripts/linux/repack_dds.sh` (mkdir), `dev/scripts/linux/pack_linux.sh` (usage + default arg), `dev/tools/dds_l10n/repack_dds_all_l10n.py:19-20` (`OUT_CONTENT_ROOT`), `dev/scripts/windows/repack_bmd.bat`, `dev/scripts/windows/repack_dt.bat` (`OUT_DIR`), `dev/scripts/windows/repack_dds.bat` (лише текст повідомлення, якщо згадує шлях)
- Test: `tests/test_stage_script_paths.py`

**Interfaces:**
- Consumes: `P3R_STAGING` (встановлює оркестратор); за відсутності — `<root>/build/staging`.
- Produces: окремі stage-скрипти, придатні до ручного запуску; вони **не** очищають staging (очищає тільки оркестратор).

- [ ] **Step 1: Write the failing tests**

```python
def test_no_script_references_unrealessentials(self):
    for p in [*ROOT.glob('dev/scripts/**/*.sh'), *ROOT.glob('dev/scripts/**/*.bat'),
              ROOT/'dev/tools/dds_l10n/repack_dds_all_l10n.py', *ROOT.glob('dev/tools/build/*.py')]:
        self.assertNotIn('UnrealEssentials', p.read_text(errors='replace'), p)
def test_dds_repack_output_follows_env(self):
    m = load('repack_dds_all_l10n', ...)  # з P3R_STAGING=<tmp>/build/staging у os.environ до імпорту
    self.assertEqual(Path(m.OUT_CONTENT_ROOT), tmp/'build/staging/P3R/Content')
def test_shell_scripts_parse(self):   # bash -n для кожного .sh
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_stage_script_paths -v` — Expected: FAIL.
- [ ] **Step 3: Implement.** bash: `staging=${P3R_STAGING:-"$root/build/staging"}`; `out="$staging/P3R/Content/L10N/en"`; `pack_linux.sh` default `"${1:-$staging}"`. Python: `OUT_CONTENT_ROOT = os.path.join(os.environ.get('P3R_STAGING', os.path.join(MOD_ROOT,'build','staging')), 'P3R', 'Content')`; захисна перевірка `require_allowed_write_target` лишається. bat: `if not defined P3R_STAGING set "P3R_STAGING=%~dp0..\..\..\build\staging"` і `OUT_DIR=%P3R_STAGING%\P3R\Content\L10N\en` (перевірка суфікса `L10N\en` лишається).
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `refactor(build): write stage outputs to build/staging`

---

### Task 6: Обгортки, старий GUI, тести й CI

**Files:**
- Modify: `dev/scripts/linux/build_mod.sh` (замінити повністю на `exec python3 "$root/dev/tools/build/build_mod.py" "$@"`, `--help` проксується), `dev/gui/backend.py` (видалити `full_windows`; гілка `full` = `run([sys.executable,'-u',root/'dev/tools/build/build_mod.py','--skip-png'], root, env)` на обох ОС), `tests/test_gui_backend.py` (видалити `test_windows_full_pipeline_commands`, додати тест нової гілки), `tests/test_save_place_localization.py`, `.github/workflows/ci.yml`
- Create: `dev/scripts/windows/build_mod.bat`
- Delete: `tests/test_build_mod_sh.py`
- Test: `tests/test_gui_backend.py`, `tests/test_build_wrappers.py`

**Interfaces:**
- Consumes: `build_mod.main`, прапорці Task 4.
- Produces: `build_mod.bat`: `chcp 65001 >nul`, `cd /d "%~dp0..\..\.."`, `py -3 dev\tools\build\build_mod.py %*`, `pause` при помилці, `exit /b` з кодом.

- [ ] **Step 1: Write the failing tests**

```python
def test_full_mode_calls_orchestrator_on_both_platforms(self):
    for name in ('posix','nt'):
        with patch.object(backend.os,'name',name), patch.object(backend,'run') as run:
            backend.main({**job, 'mode':'full'})
        argv = [str(a) for a in run.call_args.args[0]]
        self.assertTrue(argv[-2].endswith('build_mod.py')); self.assertEqual(argv[-1], '--skip-png')
def test_build_mod_sh_delegates(self):   # вміст містить 'dev/tools/build/build_mod.py' і '"$@"'
def test_build_mod_bat_exists_and_delegates(self):
```

`test_save_place_localization.py`: `TRANSLATED` шукати в `build/staging/P3R/Content/L10N/en/...`; якщо файла немає — згенерувати його в `setUpClass` через `dotnet dev/tools/dt/linux/P3RDtTool.dll --batch-import-xml translations/uk/dt_xml dev/tools/dt/source <tmp>/L10N/en --force`, коли DLL існує, інакше `self.skipTest('P3RDtTool.dll не зібрано')`.

- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -p "test_*.py" -v` — Expected: нові тести FAIL.
- [ ] **Step 3: Implement** обгортки, `backend.py`, тест локалізації.
- [ ] **Step 4: CI** — у `.github/workflows/ci.yml`, job `tests-and-tools`, після unit-тестів додати кроки:
  - `python3 -m py_compile dev/tools/build/*.py`
  - `python3 dev/tools/build/build_mod.py --check-only`
  - крок `Root is clean` з `if: github.ref == 'refs/heads/main' || github.base_ref == 'main'`: `test ! -e ModConfig.json && test ! -e icon.png && test ! -e UnrealEssentials`
  (DLL уже збирається кроком `Build P3RDtTool for Linux`, тож тест локалізації в CI виконується, а не пропускається.)
- [ ] **Step 5: Run** повний набір тестів — Expected: PASS (крім позначених skip без DLL локально).
- [ ] **Step 6: Commit** `refactor(build): route wrappers and legacy GUI through orchestrator; update CI`

---

### M1: Перевірка проти `GAME_PAKS` і наповнення `mod/static/` (вручну, Tymotei)

Потрібні реальні `RETOC` і `GAME_PAKS` у `config.local.env`. Виконується на машині користувача.
Передумови: `git status --short UnrealEssentials` порожній (джерело — закомічені файли); `GAME_PAKS` містить лише ванільні `pakchunk*.utoc` (без попередніх збірок мода).

- [ ] **Step 1:** `python3 dev/tools/build/audit.py vanilla --source UnrealEssentials --out workspace/audit/vanilla-check.csv`
  Expected: звіт для 329 не-генерованих файлів (131 `vanilla-template` + 2 `font-duplicate` + 196 `unknown`) з підсумком `identical / modified / missing-in-game`.
- [ ] **Step 2:** Переглянути `modified` разом із користувачем. Потім `python3 dev/tools/build/audit.py populate-static --source UnrealEssentials --report workspace/audit/vanilla-check.csv`
  Expected: `mod/static/P3R/Content/Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset` (завжди) + усі `modified`/`missing-in-game`, окрім рядків `font-duplicate` (`.ufont` пропускаються, див. spec §6.3.1).
- [ ] **Step 3: Commit** `feat(mod): add static resources not produced by the build` (лише `mod/static/`).

### M2: Перевірна збірка (вручну)

- [ ] **Step 1 (старе):** `git worktree add --detach workspace/verify-main $(git merge-base HEAD origin/main)`; у ньому `FONT_PAK` не задавати (або вказати його власний `dev/tools/iostore/fonts.pak`) і виконати `./dev/scripts/linux/build_mod.sh --skip-png` → запам'ятати `workspace/verify-main/dist/<час-A>/reports`.
- [ ] **Step 2 (нове):** на гілці `./dev/scripts/linux/build_mod.sh --skip-png` → `dist/<час-B>/reports`.
- [ ] **Step 3:** `python3 dev/tools/build/compare_builds.py <A>/reports <B>/reports --expected-dropped workspace/audit/vanilla-check.csv`
  Expected: `replacements` і `additional-assets` ідентичні; відрізняються лише відфільтровані `identical`-ресурси (кількість виводиться), решта — `Збірки ідентичні.`, код 0. Будь-яка інша розбіжність → зупинка, розбір з користувачем, без переходу до Task 7.

---

### Task 7: Видалення Reloaded-II і `UnrealEssentials/` з Git

Виконується лише після M1 і M2.

**Files:**
- Delete (git): `UnrealEssentials/`, `ModConfig.json`, `icon.png`
- Modify: `.gitignore` (додати `/UnrealEssentials/`, `/.superpowers/`)
- Test: `tests/test_repository_layout.py`

- [ ] **Step 1: Write the failing test**

```python
def test_root_has_no_reloaded_artifacts(self):
    for name in ('ModConfig.json','icon.png','UnrealEssentials'):
        self.assertFalse((ROOT/name).exists(), name)
def test_static_font_is_present(self):
    self.assertTrue((ROOT/'mod/static/P3R/Content/Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset').is_file())
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_repository_layout -v` — Expected: FAIL.
- [ ] **Step 3:** `git rm -r -q UnrealEssentials ModConfig.json icon.png`; оновити `.gitignore`. (Робоча копія користувача: Git зберігає ці файли в історії; окремий бекап не потрібен.)
- [ ] **Step 4: Run** тест і весь набір — Expected: PASS; `python3 dev/tools/build/build_mod.py --check-only` — Expected: код 0.
- [ ] **Step 5: Commit** `chore: drop Reloaded-II metadata and committed UnrealEssentials build output`

---

### Task 8: Документація

**Files:**
- Modify: `README.md`, `docs/BACKUP_AND_RESTORE.md`, `docs/BUILD_ALL_LINUX.md`, `docs/DDS_L10N_PIPELINE.txt`, `docs/DT_ADDITIONAL_ASSETS.md`, `docs/DT_TEXT_FIX.md`, `docs/PACK_LINUX.md`, `docs/LOCAL_OUTPUTS.md`, `docs/REPOSITORY_REORGANIZATION.md`, `docs/WINDOWS_TOOL_SETUP.md`, `dev/tools/dds_l10n/DDS_L10N_PIPELINE.txt`, `dev/tools/dt/DT_PIPELINE.txt`, `dev/gui/README.md`, `texture/README.md` (лише згадки шляхів)
- Test: `tests/test_repository_layout.py` (розширити)

- [ ] **Step 1: Write the failing test**

```python
def test_docs_do_not_mention_reloaded(self):
    pattern = re.compile(r'UnrealEssentials|Reloaded|ModConfig|p3rpc\.essentials|UTOC\.Stream', re.I)
    docs = [ROOT/'README.md', *ROOT.glob('docs/*.md'), *ROOT.glob('docs/*.txt'),
            ROOT/'dev/gui/README.md', *ROOT.glob('dev/tools/*/*.txt')]
    for p in docs:
        if p.name == 'REPOSITORY_REORGANIZATION.md': continue  # історичний розділ дозволено
        self.assertIsNone(pattern.search(p.read_text(errors='replace')), p)
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Write docs.** `README.md`: таблиця папок (`mod/static/`, `build/staging/`, без `UnrealEssentials/`), розділ «Встановлення для гравців» (створити `P3R/Content/Paks/~mods/`, покласти три файли `pakchunk999-Ukrainian_P.*` з ZIP; видалення — видалити їх), розділ збірки (`build_mod.sh` / `build_mod.bat`, `--check-only`). `REPOSITORY_REORGANIZATION.md`: на початок — підсумок цієї реорганізації з датою (відмова від Reloaded-II, staging, `mod/static`, аудит). Інші — заміна шляхів `UnrealEssentials/...` на `build/staging/...` та прибирання інструкцій Reloaded.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `docs: native ~mods installation and new build layout`

---

### M3: Приймання фази 1 (вручну, перед злиттям у `main`)

- [ ] **Захищені шляхи:** `git ls-files -s xml dt_xml translations crowdin.yml | sha256sum` збігається з `workspace/audit/protected-before.sha256`.
- [ ] **Linux:** свіжий клон гілки в шлях з пробілами → `config.local.env` → `./dev/scripts/linux/build_mod.sh --skip-png` → `ГОТОВО`.
- [ ] **Windows:** `dev\scripts\windows\build_mod.bat --check-only` → код 0; за наявності гри — повна збірка.
- [ ] **У грі без Reloaded-II:** чиста інсталяція, `Paks/~mods/` з трьома файлами. Перевірити: діалоги, DT-назви (персони, вороги), текстури UI (бій, титульний екран), шрифти, екран збережень (назви місць, день/час). Результат записати в Obsidian `QA/2026-12-…-native-mods.md`.
- [ ] **Поза фазою 1:** часткова збірка (`--partial`, лише `ready`-текстури) реалізується в плані фази 2 поверх `readiness.json`; фаза 1 лише лишає параметр `dds_dir` у `plan_stages`.
- [ ] **Злиття:** PR `refactor/native-mods-gui → main` (опис закінчується рядками атрибуції PR із налаштувань сесії). `l10n_main` не чіпати.
