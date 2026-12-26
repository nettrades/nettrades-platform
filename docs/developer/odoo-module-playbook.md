# Odoo module playbook

How to change, install and repair the Odoo modules of this repository. They stay until the platform no longer needs Odoo ([exit plan](odoo-exit-plan.md)); build nothing new on them. How a module is made: [Building Odoo modules](building-odoo-modules.md).

## How modules get into the container

Modules are **baked into the image**, not volume-mounted:

- `prepare-odoo-addons.sh` copies everything into `deploy/docker/odoo-modules/`.
- `Dockerfile.odoo` does `COPY odoo-modules/ /mnt/extra-addons/`.
- Therefore, any change to a module source file requires:
1. `./scripts/prepare-odoo-addons.sh --force`
2. `docker compose build odoo`
3. `docker compose stop odoo && docker compose rm -f odoo && docker compose up -d odoo`

Editing a module source and only recreating the container (without
rebuilding the image) will **not** pick up the change.

## Dockerfile.odoo structure

Two-stage pip install. **Do not collapse into one stage.**

- **Stage 1**: pre-installs `typing-extensions`, `idna`, `charset-normalizer` with `--ignore-installed` so they shadow the Debian copies. This is needed because Debian installs these without RECORD files, and pip cannot uninstall them.

- **Stage 2**: installs `pandas`, `numpy`, `scikit-learn`, `requests`, `openai`, `anthropic`, `pdfplumber` **without** `--ignore-installed`. Using `--ignore-installed` here forces pip to upgrade `cryptography`, which breaks the Debian-provided `pyOpenSSL 23.2.0` and causes:

```text

AttributeError: module 'lib' has no attribute 'GEN_EMAIL'

```

**Never add `--ignore-installed` to stage 2.**

## How to add a field to a Odoo model and expose it in a view

1. Add the field in `models/*.py`.

2. Add `<field name="X"/>` to the view XML.

3. Add the new XML file to `__manifest__.py` if it's a new view.

4. Check any file that defines both menuitems and actions. Menuitems should be after actions.

## Key commands

Every change to a Odoo module source requires the same three-step dance:

```bash
# 1. From project root: copy sources into Docker build context
./scripts/prepare-odoo-addons.sh --force

# 2. From deploy/docker/: rebuild the image (pip stages are cached)
cd deploy/docker && docker compose build odoo

# 3. From deploy/docker/: recreate the container
docker compose stop odoo && docker compose rm -f odoo && docker compose up -d odoo

# 4. Wait for Odoo to boot, then run the installer
sleep 15
cd ~/nettrades-platform && ./scripts/install-modules.sh --force --auto

```

Do not skip step 2. Editing module source and only recreating the container does nothing — modules are baked into the image, not volume-mounted.

## Pre-Flight Validation for Odoo Modules (`prepare-odoo-addons.sh`)

Run this **before** any `docker compose build`. If it fails, do not rebuild.

## Checks that run, in order

1. **Manifest validation**: every file referenced in every `__manifest__.py` exists. Fail-loud. Aborts.
2. **XML parse**: every `.xml` parses with Python's ElementTree. Aborts.
3. **Python compile**: every `.py` compiles. Aborts.
4. **`attrs=` / `states=` check**: two-tier. Strips XML comments first, then looks for the literal attribute names. Warns (does not abort). See below. 
5. **`<group expand>` check**: warns only.
6. **UTF-8 verification**: two-tier. Aborts on project-owned files, warns on  vendored files. 
7. **Line-ending conversion** (dos2unix).
8. **Module count**.

## The attrs= check is advisory

Odoo 19 still loads views with `attrs=` and emits a deprecation warning. Only `<group expand="0">` inside `<search>` is a hard failure. Blocking the build on `attrs=` was tried and reverted — it prevented the UTF-8 check from running.

## The UTF-8 check is two-tier

This is important and not obvious.

- **`nettrades_*` files** (project-owned): hard error on non-UTF-8. Aborts.
- **Everything else** (vendored): warning. Does not abort.

The rationale: a non-UTF-8 byte in project code is a bug you introduced and want to catch. A non-UTF-8 byte in vendored code is an upstream defect that only matters if the module is loaded. It should not block your build.

The check catches:
- Windows-1252 em-dash (`0x97`)
- Windows-1252 en-dash (`0x96`)
- Curly quotes (`0x91`–`0x94`, `0x96`–`0x97`)
- Any other non-UTF-8 byte

**If Odoo ever reports `manifest not found` for a module that visibly has a manifest**, run this:

```bash
docker compose exec -T odoo python3 -c "
import ast
with open('/mnt/extra-addons/MODULE/__manifest__.py', 'rb') as f:
  content = f.read()
try:
  ast.literal_eval(content.decode('utf-8'))
  print('Parses OK')
except Exception as e:
  print('PARSE ERROR:', type(e).__name__, '-', e)
"
```

That is the exact same code path Odoo uses. If it fails, you have a non-UTF-8 byte. This diagnostic found the problem in minutes after four rounds of guessing.

## What the pre-flight does NOT catch

* **Duplicate XML IDs across files.** If `config_views.xml` and `self_improving_config_views.xml` both declare `id="view_self_improving_config_form"`, only the one in the manifest matters.

* **Nested view model mismatch.** A `<field>` inside a nested list is checked against the outer model by the audit script. False positives for One2many/Many2many views.

* **Missing method references in buttons.** `action_parse_cv` on a button is only validated when the button is clicked, not at install.

## Diagnose a module that fails to install

1. Read the last 40 lines of the install log at logs/install-modules-*.log.

2. If the error is manifest not found, run the ast.literal_eval check.

3. If the error mentions an XML file at a line number, look at that exact line. Common causes: `attrs=` inside `<field>`, references to

4. non-existent fields, menuitem before action.

    If the module is marked `not installable, skipped`, reset its DB state:
```sql

    UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'MODULE';
```
    Then rerun the installer.

## Confirm that a module actually installed (not just reported as success)

Before `install-modules.sh` had the grep check, it would report success on modules that Odoo skipped. Now it catches them. But to double-check:

```bash

docker compose exec -T postgres psql -U odoo -d odoo -c \
  "SELECT name, state FROM ir_module_module WHERE name LIKE 'nettrades_%' ORDER BY name;"
```

Every row should have `state = 'installed'`.

## Troubleshooting Playbook for Odoo Modules

Use this when a module fails to install. The classes of error are finite; each has a signature.

### Error Class 1 — `No matching record found for external id 'model_xxx'`

**Symptom:**

```text

Exception: Module loading <mod> failed: file <mod>/security/ir.model.access.csv could not be processed:
No matching record found for external id 'model_xxx'

```

**Cause:** The CSV's `model_id:id` column references a model that doesn't exist, or the model's _name doesn't match.

**Fix:**

1.     Grep for the actual `_name` values in the module:
```bash

    grep -hE "^\s*_name\s*=" odoo-modules/<mod>/models/*.py | sed -E "s/.*'([a-z_.]+)'.*/\1/"
```
2. For each, the correct XML ID is `model_<name_with_underscores>`.

3. Update the CSV accordingly.

### Error Class 2 — `Field "X" does not exist in model "Y"`

**Symptom:**

```text

odoo.tools.convert.ParseError: while parsing .../views/<file>.xml
Error while validating view near:
    <field name="X"/>
Field "X" does not exist in model "Y"
```

**Cause:** A view references a field that the model doesn't declare.

**Fix — three options:**

1. **Rename in the view** — the field exists under a different name:

```bash

    grep -n "def _name\|= fields\." odoo-modules/<mod>/models/<model>.py | grep -i "keyword"
```

2. **Add the field to the model** if it's genuinely needed.

3. **Remove the field from the view** if it's obsolete.

### Error Class 3 — `AssertionError: Field X with unknown comodel_name 'Y'`

**Symptom:**

```text

File ".../fields_relational.py", line 93, in setup_nonrelated
    assert self.comodel_name in model.pool, \
AssertionError: Field <model>.<field> with unknown comodel_name '<comodel>'

```

**Cause:** A Many2one, One2many, or Many2many field points at a model that isn't loaded.

**Fix — two options:**

1. **Add the module containing the comodel to** `depends`:

```bash

    grep -rn "_name = '<comodel>'" odoo-modules/

```

That tells you which module owns it. Add that module to depends.

2. **Change the comodel** to a model that's already loaded, or remove the field.

### Error Class 4 — `AssertionError` (bare) in `add_to_registry`

**Symptom:**

```text

File ".../model_classes.py", line 157, in add_to_registry
    assert is_model_definition(model_def)
AssertionError
```

**Cause:** A class in the module's namespace inherits a base model with an invalid _name / _inherit combination.

**Fix:** The most common causes:

* Model declared with _name twice

* Class inheriting both models.Model and models.TransientModel

* _inherit set to a Python class rather than a string

* Model name clashes with an already-loaded module

### Error Class 5 — ValueError: Invalid field 'X' in 'model'

**Symptom:**

```text

File ".../odoo/orm/models.py", line 4660, in create
    raise ValueError(f"Invalid field {field_name!r} in {self._name!r}")
ValueError: Invalid field 'X' in 'model'

```

**Cause:** Usually in an XML data file — a <record> or <field> that references a nonexistent field on the model. In res.groups specifically, Odoo 19 removed category_id.

**Fix:** Remove the invalid field reference from the XML.

### Error Class 6 — Syntax errors

**Symptom:**

```text

SyntaxError: 'return' outside function
```

or

```text

SyntaxError: invalid syntax
```

**Cause:** Editing accidents — a `def` line was deleted, indentation was wrong, or a stray character crept in.

**Fix:** Run Python's parser on the file:

```bash

python3 -c "import ast; ast.parse(open('<file>').read())"
```

That gives you the exact line number.

### Error Class 7 — XML schema / RNG validation

**Symptom:**

```text

odoo.tools.convert: The XML file '<file>' does not fit the required schema!
AssertionError: Element odoo has extra content: <tag>, line N
```

**Cause:** The XML has a construct that Odoo 19's RelaxNG schema rejects. Common culprits:

    CDATA blocks in `<field name="help">` (must be plain XML)

    Deprecated `<tree>` tag (use `<list>` in Odoo 17+)

    Unescaped `<`, `>`, `&` inside attribute values (use `&lt;`, `&gt;`, `&amp;`)

**Fix:** Reorder, escape, or remove.

### Error Class 8 — Duplicate XML ID

**Symptom:**

```text

Duplicate id '<xmlid>' in module <module>
```

**Cause:** Two files in the same module declare the same id on a <record>, <menuitem>, etc.

**Fix:**

```bash

grep -rn 'id="<xmlid>"' odoo-modules/<module>/
```

Remove one of them.

### Error Class 9 — Non-UTF-8 characters

**Symptom:**

```text

UnicodeDecodeError: 'utf-8' codec can't decode byte 0x97 in position NNN
```

or

```text

grep: <file>: binary file matches
file: <file>: Non-ISO extended-ASCII text
```

**Cause:** A file was saved with Windows-1252 encoding instead of UTF-8. Usually from pasting from a browser or Word.

**Fix:** Run the normalization script (see scripts/normalize-encoding.py if it exists; otherwise re-save the file from WSL VS Code):

```bash

python3 -c "
from pathlib import Path
p = Path('<file>')
text = p.read_bytes().decode('cp1252', errors='replace')
for a, b in [('\u2014', '-'), ('\u2019', \"'\"), ('\u201c', '\"'), ('\u201d', '\"'), ('\u00d7', 'x')]:
    text = text.replace(a, b)
p.write_text(text, encoding='utf-8')
print('Fixed:', p)
"
```

### Error Class 10 — `Module not found` for a dependency

**Symptom:**

```text

module <mod>: <dep> is not installed
```

or the module silently fails with no visible error.

**Cause:** The depends list references a module that isn't installed and isn't in the install order.

**Fix:** Check install-modules.sh:

```bash

grep -A15 "MODULES=(" scripts/install-modules.sh
```

Add the missing dependency before the module that needs it.

## Diagnostic Playbook for Odoo Modules

Symptom → action. 

| Symptom | First check | Likely cause |
|---|---|---|
| `manifest not found` for a module with a visible manifest | `ast.literal_eval` UTF-8 check (see below) | Non-UTF-8 byte (Windows-1252 em-dash, etc.) |
| `AttributeError: module 'lib' has no attribute 'GEN_EMAIL'` |	`docker exec odoo python3 -c "import cryptography, OpenSSL; print(cryptography.__version__, OpenSSL.__version__)"` | `cryptography 50.x` shadowing `pyOpenSSL 23.2.0`. See [Dockerfile.odoo structure](#dockerfileodoo-structure) for the fix — never re-add `--ignore-installed` to stage 2 of `Dockerfile.odoo`. |
| `ParseError: Since 17.0, the "attrs" and "states" attributes are no longer used` | grep for `attrs=` in the offending file | Migrate to `invisible="not x"` |
| `RELAXNG_ERR_INVALIDATTR: Invalid attribute expand for element group` | Search for `<group expand=` inside `<search>` | Remove the `<group>` wrapper; promote filters to top level |
| `External ID not found in the system: <module>.<action>` | Check if the `<menuitem>` appears before its `<action>` in the same file, or if the action is in a later-loaded file | Move menuitems to end of file or to a dedicated `menu_views.xml` loaded last |
| `ValueError: Invalid field 'doall' in 'ir.cron'` | grep for `doall numbercall` in the cron XML | Both fields removed in Odoo 17 |
| `ValueError: Invalid field name 'access_...'` | Check the first line of the CSV | ir.model.access.csv missing header row |
| `WARNING: module X: not installable, skipped` and no error | 	Query `ir_module_module` for its state | Stuck in `to install` from a prior failure. Reset with SQL (see below). |
| `AttributeError: 'x' object has no attribute '_y'` on model class | grep for `def __init__` in the model | Odoo 19 forbids instance state on models. Move to module-level dict. |
| Button does nothing on click | grep for the button's `name=` in the model | Button calls a controller method or a method that doesn't exist |
| `Python syntax error` in a file  | `that looked fine` | `python3 -m py_compile <file>` | Unterminated string, usually a missing quote |

## The ast.literal_eval UTF-8 diagnostic

When Odoo says "manifest not found" but `ls` shows the file exists:

```bash

docker compose exec -T odoo python3 -c "
import ast
with open('/mnt/extra-addons/MODULE/__manifest__.py', 'rb') as f:
    content = f.read()
print('File size:', len(content), 'bytes')
print('First 20 bytes (hex):', content[:20].hex())
try:
    manifest = ast.literal_eval(content.decode('utf-8'))
    print('Parses OK. Keys:', sorted(manifest.keys()))
    print('installable:', manifest.get('installable'))
except Exception as e:
    print('PARSE ERROR:', type(e).__name__, '-', e)
"
```

This is the exact code path Odoo uses. If it says `PARSE ERROR: UnicodeDecodeError`, you have a non-UTF-8 byte. The position in the error message tells you where.
Resetting a stuck module state

```bash

docker compose exec -T postgres psql -U odoo -d odoo -c \
  "UPDATE ir_module_module SET state = 'uninstalled' WHERE name = 'MODULE';"
```

Only do this if the module's manifest has been fixed and the file is verified to be valid. Otherwise the module will be skipped again. Confirming a module is actually installed (not just "reported as installed")

```bash

docker compose exec -T postgres psql -U odoo -d odoo -c \
  "SELECT name, state FROM ir_module_module WHERE name LIKE 'nettrades_%' ORDER BY name;"
```

Every row should say installed.

## Reading Odoo logs

* Odoo writes to stdout inside the container. Docker Compose captures it.

* `docker compose logs --tail=N odoo` shows the last N lines.

* The install script writes a copy to `logs/install-modules-*.log`. That log has the complete run, not just the last N lines.

* Odoo's per-module load line is: `Module X loaded in N.NNs, N queries`. If a module is skipped, you'll see not installable, skipped instead.

## Order to Install Modules (do not reorder)

The `scripts/install-modules.sh` file contains the correct order. The key
constraint: a module must come AFTER everything it depends on.

Verified dependency edges:

  nettrades_core          → (none)
  nettrades_queue         → (none)
  nettrades_notifications → nettrades_core
  nettrades_llm_config    → nettrades_core, llm
  nettrades_ask_someone   → nettrades_core, payment, mail
  nettrades_good_answer   → nettrades_core, llm, mail
  nettrades_fairness      → nettrades_core, nettrades_good_answer
  nettrades_data_collection → nettrades_core, nettrades_good_answer,
                              nettrades_ask_someone
  nettrades_loop          → nettrades_core, nettrades_data_collection
  nettrades_self_improving_config → nettrades_core,
                                     nettrades_data_collection,
                                     nettrades_loop
  nettrades_gpu_admin     → nettrades_core
  nettrades_bridge (retired) → nettrades_core, nettrades_gpu_admin
  nettrades_trigger       → nettrades_data_collection
  nettrades_wireguard     → nettrades_core
  nettrades_onboarding    → nettrades_core

If you add a new module, add it to this list after all its dependencies.

## Mistakes to avoid

- **The same `md5sum` doesn't mean the file is valid.** It says that two copies are equal, not that they are UTF-8, Python or XML.
- **A terminal hides wrong characters.** A dash in Windows-1252 looks like one in UTF-8. Only a parser or a hexdump tells.
- **Exit code 0 from Odoo doesn't mean that a module was installed.** Odoo returns 0 for "not installable, skipped". Ask the database.
- **`docker compose restart` doesn't bring a changed module.** It is part of the image: build it, then recreate the container.
