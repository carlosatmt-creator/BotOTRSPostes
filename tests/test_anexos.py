"""Recebimento de anexo pela API.

O que mais importa aqui é segurança: o cliente HTTP manda um nome de arquivo, e
nada do que ele manda pode virar caminho em disco.
"""
import os

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture
def cliente_anexos(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste"})
    return c


PNG = b"\x89PNG\r\n\x1a\n" + b"conteudo de imagem" * 10


# ---------------------------------------------------------------- upload
def test_envia_e_recebe_um_id(cliente_anexos, temp_uploads):
    r = cliente_anexos.post("/anexos", files={"arquivo": ("foto local.png", PNG, "image/png")})
    assert r.status_code == 201, r.text

    corpo = r.json()
    assert corpo["nome_original"] == "foto local.png"
    assert corpo["tamanho"] == len(PNG)
    assert corpo["id"].endswith(".png")
    assert os.path.isfile(os.path.join(temp_uploads, corpo["id"]))


def test_o_nome_enviado_pelo_cliente_e_descartado(cliente_anexos, temp_uploads):
    """O nome só serve para descobrir a extensão — o resto vira uuid.

    Elimina de uma vez path traversal, colisão entre uploads e caractere
    estranho no sistema de arquivos.
    """
    r = cliente_anexos.post("/anexos", files={"arquivo": ("../../.env.png", PNG, "image/png")})
    assert r.status_code == 201

    id_anexo = r.json()["id"]
    assert ".." not in id_anexo and "/" not in id_anexo and "\\" not in id_anexo
    assert os.path.isfile(os.path.join(temp_uploads, id_anexo))


@pytest.mark.parametrize("nome", ["script.exe", "planilha.xlsx", "sem_extensao", "codigo.py"])
def test_recusa_extensao_fora_da_lista(cliente_anexos, nome):
    r = cliente_anexos.post("/anexos", files={"arquivo": (nome, b"conteudo", "application/octet-stream")})
    assert r.status_code == 422
    assert "não é aceita" in r.json()["detail"]


def test_recusa_arquivo_grande_demais(cliente_anexos, core):
    grande = b"x" * (core.TAMANHO_MAXIMO_ANEXO_BYTES + 1024)
    r = cliente_anexos.post("/anexos", files={"arquivo": ("enorme.png", grande, "image/png")})
    assert r.status_code == 413


def test_recusa_arquivo_vazio(cliente_anexos):
    r = cliente_anexos.post("/anexos", files={"arquivo": ("vazio.png", b"", "image/png")})
    assert r.status_code == 422


def test_upload_exige_token(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "segredo")
    import api
    c = fastapi_testclient.TestClient(api.app)
    r = c.post("/anexos", files={"arquivo": ("foto.png", PNG, "image/png")})
    assert r.status_code == 401


# ---------------------------------------------------------------- resolução do id
@pytest.mark.parametrize("id_malicioso", [
    "../../../etc/passwd.png",
    r"..\..\.env.png",
    "/etc/passwd.png",
    "subpasta/foto.png",
])
def test_caminho_de_upload_barra_id_perigoso(core, id_malicioso):
    """A defesa não confia em inspecionar a string: resolve e confere a pasta."""
    assert core.caminho_de_upload(id_malicioso) is None


def test_caminho_de_upload_barra_extensao_estranha(core, temp_uploads):
    intruso = os.path.join(temp_uploads, "malicioso.sh")
    with open(intruso, "wb") as f:
        f.write(b"#!/bin/sh")
    assert core.caminho_de_upload("malicioso.sh") is None


def test_caminho_de_upload_barra_id_inexistente(core):
    assert core.caminho_de_upload("naoexiste.png") is None


# ---------------------------------------------------------------- uso no fluxo
def test_anexo_chega_ao_agendamento_e_sai_de_temp_uploads(cliente_anexos, core, temp_uploads):
    """O caminho completo: upload → criação → arquivo movido para fora da varredura."""
    from datetime import timedelta

    id_anexo = cliente_anexos.post(
        "/anexos", files={"arquivo": ("localizacao.png", PNG, "image/png")}).json()["id"]
    obra = (core.agora_br() + timedelta(days=6)).date()

    r = cliente_anexos.post("/agendamentos", json={
        "empresa": "OnNet", "cidade": "Patos de Minas",
        "data_obra": obra.isoformat(),
        "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
        "localizacao": "https://maps.google.com/?q=-18,-46",
        "anexos": [id_anexo],
    })
    assert r.status_code == 201, r.text
    assert r.json()["anexos"] == 1

    assert not os.path.exists(os.path.join(temp_uploads, id_anexo)), \
        "tem que SAIR de temp_uploads, senão a varredura de 24h o apagaria"


def test_anexo_sobrevive_a_varredura_depois_de_usado(cliente_anexos, core, temp_uploads, anexos_dir):
    """O motivo de mover: um agendamento para daqui a 10 dias precisa da foto."""
    from datetime import timedelta

    id_anexo = cliente_anexos.post(
        "/anexos", files={"arquivo": ("foto.png", PNG, "image/png")}).json()["id"]
    obra = (core.agora_br() + timedelta(days=10)).date()
    cliente_anexos.post("/agendamentos", json={
        "empresa": "OnNet", "cidade": "Patos de Minas", "data_obra": obra.isoformat(),
        "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
        "localizacao": "https://maps.google.com/?q=-18,-46", "anexos": [id_anexo],
    })

    guardado = os.path.join(anexos_dir, id_anexo)
    envelhecido = os.stat(guardado).st_mtime - 10 * 24 * 3600
    os.utime(guardado, (envelhecido, envelhecido))
    core.limpar_uploads_antigos(horas=24)

    assert os.path.isfile(guardado)


def test_upload_nao_usado_e_varrido_em_24h(cliente_anexos, core, temp_uploads):
    """Quem sobe arquivo e desiste não deixa lixo eterno no servidor."""
    id_anexo = cliente_anexos.post(
        "/anexos", files={"arquivo": ("esquecida.png", PNG, "image/png")}).json()["id"]
    solto = os.path.join(temp_uploads, id_anexo)

    envelhecido = os.stat(solto).st_mtime - 48 * 3600
    os.utime(solto, (envelhecido, envelhecido))
    core.limpar_uploads_antigos(horas=24)

    assert not os.path.exists(solto)


def test_recusa_criacao_com_anexo_inexistente(cliente_anexos, core):
    """Recusar, não ignorar: chamado sem a foto é problema para a equipe de campo."""
    from datetime import timedelta

    obra = (core.agora_br() + timedelta(days=6)).date()
    r = cliente_anexos.post("/execucoes", json={
        "empresa": "OnNet", "cidade": "Patos de Minas", "data_obra": obra.isoformat(),
        "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
        "localizacao": "https://maps.google.com/?q=-18,-46",
        "anexos": ["naoexiste.png"],
    })
    assert r.status_code == 422
    assert "não encontrado" in r.json()["detail"]
