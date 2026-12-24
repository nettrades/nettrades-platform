"""tools/llm_factory.py reads nothing from Odoo (#25, ADR-043, ADR-045).

The factory builds the Coordinator's local engine model from the
environment phase-deploy.sh writes (LLM_BASE_URL, MODEL_NAME,
DYNAMO_API_KEY). Other providers are registered on the Coordinator
(inference_providers, keys in OpenBao) and chosen by placement.
"""

import re

import operational_mode as om
from conftest import REPO

SRC = (REPO / "src" / "core" / "tools" / "llm_factory.py").read_text()


def test_no_odoo_call_or_odoo_setting():
    code = "\n".join(
        line for line in SRC.splitlines() if not line.lstrip().startswith("#")
    )
    for needle in (
        "execute_kw",
        "jsonrpc",
        "ODOO_",
        "odoo_service_user",
        "nettrades.llm.company.config",
        "gpu.cluster",
        "import requests",
    ):
        assert needle not in code, needle


def test_no_cloud_sdk_is_built_from_a_per_company_config():
    for sdk in ("langchain_anthropic", "langchain_deepseek", "init_chat_model"):
        assert sdk not in SRC, sdk


def test_the_model_comes_from_the_environment(monkeypatch):
    from tools import llm_factory

    f = llm_factory.LLMFactory()
    f.clear_cache()
    monkeypatch.setenv("LLM_BASE_URL", "http://dynamo:8000/v1")
    monkeypatch.setenv("MODEL_NAME", "fanar-9b")
    monkeypatch.setenv("DYNAMO_API_KEY", "dyn-key-123456")
    om._remember("sovereign")
    llm = llm_factory.get_llm(company_id=1, intent="classification")
    assert llm is not None
    assert llm.model_name == "fanar-9b"
    assert str(llm.openai_api_base) == "http://dynamo:8000/v1"
    assert llm.openai_api_key.get_secret_value() == "dyn-key-123456"
    # Every company and intent gets the same local engine.
    assert llm_factory.get_llm(company_id=2, intent="screening") is llm


def test_defaults_when_unset(monkeypatch):
    from tools import llm_factory

    f = llm_factory.LLMFactory()
    f.clear_cache()
    for k in ("LLM_BASE_URL", "OPENAI_BASE_URL", "MODEL_NAME", "DYNAMO_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    om._remember("sovereign")
    llm = f.get_llm(company_id=1)
    assert str(llm.openai_api_base) == "http://llama-cpp:8080/v1"
    assert re.fullmatch(r"[\w.-]+", llm.model_name)
