"""Static checks for the OpenBao deployment scripts (no bao binary needed)."""

from conftest import REPO


def test_phase_deploy_prepares_secret_directories_before_the_first_container_starts():
    text = (REPO / "scripts" / "phase-deploy.sh").read_text()
    prep = text.index('init-openbao.sh" prepare')
    first_up = text.index("nettrades_compose up -d")
    assert prep < first_up
    assert text.index('init-openbao.sh" prepare') < text.index(
        'bash "$SCRIPT_DIR/init-openbao.sh" \\'
    )


def test_verify_deployment_checks_the_token_works_not_just_that_the_file_exists():
    text = (REPO / "scripts" / "verify-deployment.sh").read_text()
    assert "token lookup" in text and "periodic" in text
    assert "secrets/openbao_token" not in text and "secrets/app/openbao_token" in text
    assert "cannot see the unseal key" in text
