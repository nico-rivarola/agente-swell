"""Envío por Telegram: formato, secrets y que el token nunca se filtre."""
import logging

import pytest

import envio

TOKEN = "123456789:AAFakeTokenParaTeste_xyz"
CHAT_ID = "987654321"


@pytest.fixture(autouse=True)
def sin_secrets(monkeypatch):
    """Cada test arranca sin secrets, aunque tu PC los tenga definidos."""
    for nome in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(nome, raising=False)


@pytest.fixture
def telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT_ID)


class Resposta:
    def __init__(self, dados):
        self._dados = dados

    def json(self):
        return self._dados


def test_negrita_pasa_a_html():
    assert envio.para_html_telegram("🥇 *Piatã* — nota 8,5/10") == "🥇 <b>Piatã</b> — nota 8,5/10"


def test_caracteres_especiales_se_escapan():
    # Un '<' o '&' sin escapar haría que Telegram rechace todo el mensaje
    assert envio.para_html_telegram("maré < 0,5 m & vento") == "maré &lt; 0,5 m &amp; vento"


def test_modo_teste_no_llama_a_la_api(monkeypatch, capsys):
    monkeypatch.setattr(envio.requests, "post", lambda *a, **k: pytest.fail("no debía enviar"))
    assert envio.enviar("Oi", modo_teste=True) is False
    assert "Oi" in capsys.readouterr().out


def test_sin_secrets_falla():
    with pytest.raises(RuntimeError, match="TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID"):
        envio.enviar("Teste")


def test_falta_solo_el_chat_id(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    with pytest.raises(RuntimeError, match="TELEGRAM_CHAT_ID"):
        envio.enviar("Teste")


def test_envia_html_al_chat(monkeypatch, telegram):
    llamadas = []

    def post_falso(url, **kwargs):
        llamadas.append((url, kwargs))
        return Resposta({"ok": True, "result": {}})

    monkeypatch.setattr(envio.requests, "post", post_falso)
    assert envio.enviar("*Jaguaribe* nota 7") is True

    url, kwargs = llamadas[0]
    assert url.endswith("/sendMessage")
    assert kwargs["json"]["chat_id"] == CHAT_ID
    assert kwargs["json"]["text"] == "<b>Jaguaribe</b> nota 7"
    assert kwargs["json"]["parse_mode"] == "HTML"
    assert "timeout" in kwargs


def test_rechazo_no_filtra_el_token(monkeypatch, caplog, telegram):
    monkeypatch.setattr(envio.requests, "post", lambda *a, **k: Resposta(
        {"ok": False, "error_code": 400, "description": f"Bad Request: chat not found {TOKEN}"}))
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError, match="Telegram"):
        envio.enviar("Teste")
    assert "chat not found" in caplog.text     # el motivo sí aparece...
    assert TOKEN not in caplog.text            # ...el token no


def test_error_de_red_no_filtra_el_token(monkeypatch, caplog, telegram):
    def post_que_falla(url, **kwargs):
        raise envio.requests.ConnectionError(f"Max retries exceeded with url: {url}")

    monkeypatch.setattr(envio.requests, "post", post_que_falla)
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as erro:
        envio.enviar("Teste")
    assert TOKEN not in caplog.text and TOKEN not in str(erro.value)
    assert erro.value.__suppress_context__      # "from None": el traceback no trae la URL
