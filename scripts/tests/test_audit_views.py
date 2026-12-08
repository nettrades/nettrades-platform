from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "audit-views.py"
SPEC = spec_from_file_location("audit_views", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
audit_views = module_from_spec(SPEC)
SPEC.loader.exec_module(audit_views)


def test_nested_one2many_fields_use_the_comodel(tmp_path: Path) -> None:
    view = tmp_path / "view.xml"
    view.write_text(
        """<odoo><record model="ir.ui.view">
        <field name="model">self.improving.config</field>
        <field name="arch" type="xml"><form><field name="trigger_ids">
        <list><field name="name"/><field name="trigger_type"/>
        <field name="threshold_value"/></list></field></form></field>
        </record></odoo>""",
        encoding="utf-8",
    )
    model_fields = {
        "self.improving.config": {"trigger_ids", "name"},
        "trigger.config": {"name", "trigger_type", "threshold_value"},
    }
    model_relations = {"self.improving.config": {"trigger_ids": "trigger.config"}}

    assert audit_views.check_view_file(view, model_fields, model_relations) == []

    view.write_text(view.read_text(encoding="utf-8").replace("trigger_type", "not_a_field"), encoding="utf-8")
    assert audit_views.check_view_file(view, model_fields, model_relations) == [
        (str(view), "trigger.config", "not_a_field")
    ]


def test_parse_model_relations_reads_multiline_declarations(
    tmp_path: Path, monkeypatch
) -> None:
    models = tmp_path / "nettrades_example" / "models"
    models.mkdir(parents=True)
    (models / "config.py").write_text(
        """class Config:
    _name = 'self.improving.config'
    trigger_ids = fields.One2many(
        'trigger.config', 'config_id',
        string='Triggers',
    )
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(audit_views, "BASE", tmp_path)

    assert audit_views.parse_model_relations() == {
        "self.improving.config": {"trigger_ids": "trigger.config"}
    }
