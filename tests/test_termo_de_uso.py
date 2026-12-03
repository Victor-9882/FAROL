"""Aceite do Termo de Uso no primeiro acesso e a cada nova versão (RF024, RN015)."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils.http import urlencode

from core import termo
from core.historico import ExclusaoProibidaError
from core.models import AceiteTermo, RegistroAlteracao

SENHA = "senha-sintetica-123"  # nosec: dado de teste, sem relação com contas reais
TERMO = reverse("web:termo_de_uso")
INICIO = reverse("web:inicio")


@pytest.fixture(autouse=True)
def _exige_termo(settings, _termo_de_uso_ja_aceito):
    settings.TERMO_DE_USO_OBRIGATORIO = True


def _aceitar(cliente, **extra):
    return cliente.post(TERMO, {"acao": "aceitar", **extra})


# --- Bloqueio antes do aceite ----------------------------------------------------------


def test_exigencia_vem_ligada_nas_configuracoes_do_projeto():
    from farol import settings as configuracoes

    assert configuracoes.TERMO_DE_USO_OBRIGATORIO is True
    assert "web.termo.TermoDeUsoMiddleware" in configuracoes.MIDDLEWARE


@pytest.mark.parametrize("perfil_fixture", ["diretor", "membro"])
def test_sem_aceite_qualquer_tela_leva_ao_termo(client, request, perfil_fixture):
    client.force_login(request.getfixturevalue(perfil_fixture))
    for url in (INICIO, reverse("web:indicadores"), reverse("web:alunos")):
        resposta = client.get(url)
        assert resposta.status_code == 302, url
        assert resposta["Location"] == f"{TERMO}?{urlencode({'next': url})}", url


def test_login_com_credenciais_termina_no_termo(client, diretor):
    resposta = client.post(
        reverse("web:login"), {"username": diretor.username, "password": SENHA}, follow=True
    )
    assert resposta.redirect_chain[-1][0].startswith(TERMO)
    assert "Li e aceito" in resposta.content.decode()


def test_sem_aceite_escrita_tambem_e_barrada(client, diretor):
    client.force_login(diretor)
    resposta = client.post(
        reverse("web:usuario_novo"),
        {"username": "novo", "email": "novo@exemplo.org", "perfil": "MEMBRO"},
    )
    assert resposta.status_code == 302
    assert resposta["Location"] == TERMO
    assert not get_user_model().objects.filter(username="novo").exists()


def test_admin_tambem_exige_o_aceite(client, db):
    admin = get_user_model().objects.create_superuser("admin", "admin@exemplo.org", SENHA)
    client.force_login(admin)
    resposta = client.get("/admin/")
    assert resposta.status_code == 302
    assert resposta["Location"].startswith(TERMO)


def test_sem_aceite_rotas_publicas_e_saida_continuam_abertas(client, diretor):
    client.force_login(diretor)
    assert client.get(reverse("web:saude")).status_code == 200
    resposta = client.post(reverse("web:logout"))
    assert resposta.status_code == 302
    assert resposta["Location"] == reverse("web:login")


def test_tela_do_termo_sem_aceite_mostra_o_texto_e_esconde_o_menu(client, membro):
    client.force_login(membro)
    resposta = client.get(TERMO)
    html = resposta.content.decode()
    assert resposta.status_code == 200
    assert f"Versão {termo.VERSAO_VIGENTE}" in html
    assert "indicativos, nunca punitivos" in html
    assert 'name="acao" value="aceitar"' in html
    assert 'name="acao" value="recusar"' in html
    assert f'href="{reverse("web:indicadores")}"' not in html  # sem menu até aceitar
    assert reverse("web:logout") in html  # mas sempre é possível sair


# --- Aceite e recusa -------------------------------------------------------------------


def test_aceite_registra_usuario_data_e_versao_e_libera_o_acesso(client, membro):
    client.force_login(membro)
    resposta = _aceitar(client, next=reverse("web:indicadores"))
    assert resposta.status_code == 302
    assert resposta["Location"] == reverse("web:indicadores")

    aceite = AceiteTermo.objects.get(usuario=membro)
    assert aceite.versao == termo.VERSAO_VIGENTE
    assert aceite.data is not None
    assert client.get(INICIO).status_code == 200


def test_aceite_e_auditado(client, diretor):
    client.force_login(diretor)
    _aceitar(client)
    registro = RegistroAlteracao.objects.get(campo=termo.CAMPO_AUDITORIA)
    assert registro.autor == diretor
    assert registro.modelo == "core.usuario"
    assert registro.objeto_id == str(diretor.pk)
    assert registro.valor_anterior == ""
    assert registro.valor_novo == f"versão {termo.VERSAO_VIGENTE} aceita"


def test_aceitar_de_novo_nao_duplica_aceite_nem_auditoria(client, diretor):
    client.force_login(diretor)
    _aceitar(client)
    _aceitar(client)
    assert AceiteTermo.objects.filter(usuario=diretor).count() == 1
    assert RegistroAlteracao.objects.filter(campo=termo.CAMPO_AUDITORIA).count() == 1


@pytest.mark.parametrize("destino", ["https://exemplo.org/", "//exemplo.org/", ""])
def test_destino_externo_ou_vazio_vai_ao_painel(client, diretor, destino):
    client.force_login(diretor)
    resposta = _aceitar(client, next=destino)
    assert resposta["Location"] == INICIO


def test_recusa_encerra_a_sessao_sem_registrar_aceite(client, membro):
    client.force_login(membro)
    resposta = client.post(TERMO, {"acao": "recusar"}, follow=True)
    assert resposta.redirect_chain[-1][0] == reverse("web:login")
    assert "depende do aceite do Termo de Uso" in resposta.content.decode()
    assert not AceiteTermo.objects.exists()
    assert client.get(INICIO)["Location"].startswith(reverse("web:login"))


def test_acao_desconhecida_e_recusada(client, membro):
    client.force_login(membro)
    assert client.post(TERMO, {"acao": "outra"}).status_code == 400
    assert not AceiteTermo.objects.exists()


def test_quem_ja_aceitou_reve_o_termo_com_a_data_e_sem_botoes(client, diretor):
    termo.registrar_aceite(diretor)
    client.force_login(diretor)
    html = client.get(TERMO).content.decode()
    assert f"Você aceitou a versão {termo.VERSAO_VIGENTE} em" in html
    assert 'value="aceitar"' not in html
    assert f'href="{reverse("web:indicadores")}"' in html  # menu de volta


def test_anonimo_nao_ve_o_termo_sem_login(client, db):
    resposta = client.get(TERMO)
    assert resposta.status_code == 302
    assert resposta["Location"].startswith(reverse("web:login"))


# --- Nova versão -----------------------------------------------------------------------


def test_nova_versao_exige_novo_aceite(client, diretor, monkeypatch):
    termo.registrar_aceite(diretor)
    monkeypatch.setattr(termo, "VERSAO_VIGENTE", "9.9")
    client.force_login(diretor)

    assert client.get(INICIO)["Location"].startswith(TERMO)
    html = client.get(TERMO).content.decode()
    assert "mudou desde a" in html and "versão 1.0" in html

    _aceitar(client)
    assert set(AceiteTermo.objects.values_list("versao", flat=True)) == {"1.0", "9.9"}
    registro = RegistroAlteracao.objects.filter(campo=termo.CAMPO_AUDITORIA).first()
    assert (registro.valor_anterior, registro.valor_novo) == ("versão 1.0", "versão 9.9 aceita")
    assert client.get(INICIO).status_code == 200


# --- Histórico e texto -----------------------------------------------------------------


def test_aceite_nunca_e_excluido(diretor):
    aceite = termo.registrar_aceite(diretor)
    with pytest.raises(ExclusaoProibidaError):
        aceite.delete()
    with pytest.raises(ExclusaoProibidaError):
        AceiteTermo.objects.all().delete()


def test_documento_traz_a_versao_vigente_e_as_regras_que_formaliza():
    texto = termo.CAMINHO_TEXTO.read_text(encoding="utf-8")
    assert f"Versão {termo.VERSAO_VIGENTE}" in texto
    for regra in ("RN012", "RN013", "RN014"):
        assert regra in texto


def test_markdown_simples_converte_o_subconjunto_e_escapa_html():
    html = termo.markdown_simples(
        "# Título\n\n## Seção\n\nTexto **forte** <script>x</script>\n\n- um\n- dois"
    )
    assert "<h1>Título</h1>" in html
    assert "<h2>Seção</h2>" in html
    assert "<strong>forte</strong>" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<ul><li>um</li><li>dois</li></ul>" in html
