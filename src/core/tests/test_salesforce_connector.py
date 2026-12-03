"""SOQL injection, URL/path injection and the connector's import/auth bugs."""
import pytest

from odoo_proxy.connectors import soql
from odoo_proxy.connectors.salesforce import SalesforceConnector


# ---- packaging: this raised ModuleNotFoundError (from ..base) --------------
def test_connector_package_imports_and_registers_all_three():
    from odoo_proxy.connectors import ConnectorRegistry, OdooConnector, SAPConnector  # noqa: F401
    assert SalesforceConnector.__mro__[1].__name__ == "AbstractEnterpriseConnector"


# ---- literals --------------------------------------------------------------
@pytest.mark.parametrize("evil", [
    "x' OR Name != '",
    "x' OR '1'='1",
    "\\' OR 1=1 --",
    "a'; DELETE FROM Account; --",
    "line1\nline2",
])
def test_string_values_cannot_break_out(evil):
    where = soql.build_where([("Name", "=", evil)])
    # exactly one literal: starts after "= '" and ends with the final quote
    assert where.startswith(" WHERE Name = '") and where.endswith("'")
    body = where[len(" WHERE Name = '"):-1]
    # every quote inside the literal is escaped
    assert "'" not in body.replace("\\'", "")


def test_like_wildcards_in_user_text_are_literal():
    assert soql.build_where([("Name", "like", "50%_off")]) == " WHERE Name LIKE '%50\\%\\_off%'"


def test_in_list_escapes_each_item_and_rejects_empty():
    assert soql.build_where([("Id", "in", ["a", "b'c"])]) == " WHERE Id IN ('a', 'b\\'c')"
    with pytest.raises(ValueError):
        soql.build_where([("Id", "in", [])])
    with pytest.raises(ValueError):
        soql.build_where([("Id", "in", "abc")])


def test_scalar_types():
    assert soql.build_where([("Active__c", "=", True)]) == " WHERE Active__c = true"
    assert soql.build_where([("Amount", ">=", 10)]) == " WHERE Amount >= 10"
    assert soql.build_where([("X", "=", None)]) == " WHERE X = null"


# ---- identifiers -----------------------------------------------------------
@pytest.mark.parametrize("bad", [
    "Name FROM User--", "Id, (SELECT Id FROM Contact)", "a b", "1abc", "",
    "Name; DROP", "../../services/data", "Account%00", None, 5,
])
def test_bad_identifiers_rejected(bad):
    with pytest.raises(ValueError):
        soql.quote_ident(bad)


def test_valid_identifiers_accepted():
    for ok in ("Account", "Custom_Obj__c", "Owner.Profile.Name", "Name"):
        assert soql.quote_ident(ok) == ok


def test_field_name_injection_in_condition_rejected():
    with pytest.raises(ValueError):
        soql.build_where([("Name = 'x' OR Id", "=", "y")])


# ---- the silent-widening bugs ---------------------------------------------
@pytest.mark.parametrize("domain", [["|", ("A", "=", 1), ("B", "=", 2)], [("A", "regex", "x")],
                                    [("A", "=")], ["&"]])
def test_unsupported_domain_raises_instead_of_being_dropped(domain):
    with pytest.raises(ValueError):
        soql.build_where(domain)


# ---- ORDER BY / limits -----------------------------------------------------
def test_order_validation():
    assert soql.validate_order("Name DESC, CreatedDate asc") == "Name DESC, CreatedDate asc"
    for bad in ("Name; DROP", "Name DESC, (SELECT 1)", "1", "Name--"):
        with pytest.raises(ValueError):
            soql.validate_order(bad)


def test_limit_and_offset_are_bounded_ints():
    q = soql.build_query("Account", None, [], limit=10**9, offset=-5)
    assert q.endswith("LIMIT 2000 OFFSET 0")
    with pytest.raises(ValueError):
        soql.build_query("Account", None, [], limit="1; DROP")


def test_record_id_validation():
    assert soql.validate_id("0015g00000AbCdE")        # 15
    assert soql.validate_id("0015g00000AbCdEAAA")     # 18
    for bad in ("../../x", "001?fields=x", "", "short", "0015g00000AbCdE/../"):
        with pytest.raises(ValueError):
            soql.validate_id(bad)


# ---- connector-level: capture the real HTTP request ------------------------
class _FakeResp:
    status_code = 200
    text = "{}"

    def raise_for_status(self): pass

    def json(self): return {"records": [], "id": "0015g00000AbCdE"}


@pytest.fixture()
def sf(monkeypatch):
    c = SalesforceConnector({"client_id": "i", "client_secret": "s"})
    c.access_token, c.instance_url, c._authenticated = "tok", "https://x.my.salesforce.com", True
    calls = []

    def fake_request(method, url, **kw):
        calls.append((method, url, kw))
        return _FakeResp()
    monkeypatch.setattr(c.session, "request", fake_request)
    return c, calls


def test_search_sends_query_as_encoded_param_not_in_url(sf):
    c, calls = sf
    c.search("Account", [("Name", "=", "x' OR Name != '&evil=1")])
    method, url, kw = calls[0]
    assert "?" not in url and "evil" not in url and " " not in url
    assert kw["params"]["q"].startswith("SELECT Id, Name FROM Account WHERE Name = 'x\\' OR")


def test_read_fields_cannot_inject_query_params(sf):
    c, calls = sf
    with pytest.raises(ValueError):
        c.read("Account", "0015g00000AbCdE", fields=["Name&q=SELECT"])
    c.read("Account", "0015g00000AbCdE", fields=["Name", "Type"])
    assert calls[0][2]["params"] == {"fields": "Name,Type"}


@pytest.mark.parametrize("call", [
    lambda c: c.read("../../services/data", "0015g00000AbCdE"),
    lambda c: c.update("Account", "../x", {}),
    lambda c: c.delete("Account", "0015g00000AbCdE/../../x"),
    lambda c: c.create("Account/../Other", {}),
])
def test_path_traversal_rejected_before_any_request(sf, call):
    c, calls = sf
    with pytest.raises(ValueError):
        call(c)
    assert calls == []


# ---- authenticate(): posted to 'None/services/oauth2/token' ----------------
def test_authenticate_uses_a_real_login_url(monkeypatch):
    seen = {}

    def fake_post(url, data=None, timeout=None):
        seen["url"] = url
        r = _FakeResp()
        r.json = lambda: {"access_token": "t", "instance_url": "https://acme.my.salesforce.com", "id": "u"}
        return r
    monkeypatch.setattr("odoo_proxy.connectors.salesforce.requests.post", fake_post)
    c = SalesforceConnector({"client_id": "i", "client_secret": "s"})
    out = c.authenticate("u", "p")
    assert seen["url"] == "https://login.salesforce.com/services/oauth2/token"
    assert out["success"] and c.instance_url == "https://acme.my.salesforce.com"
    c2 = SalesforceConnector({"instance_url": "https://test.salesforce.com/"})
    c2.authenticate("u", "p")
    assert seen["url"] == "https://test.salesforce.com/services/oauth2/token"
