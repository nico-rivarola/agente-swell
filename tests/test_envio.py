"""Canales de envío: Telegram, WhatsApp y la elección según los secrets."""
import logging

import pytest

import envio

TOKEN = "123456789:AAFakeTokenParaTeste_xyz"
CHAT_ID = "987654321"
APIKEY = "1234567"
TELEFONE = "+5571999998888"


@pytest.fixture(autouse=True)
def sin_secrets(monkeypatch):
    """Cada test arranca sin secrets, aunque tu PC los tenga definidos."""
    for nome in ("CALLMEBOT_APIKEY", "WHATSAPP_PHONE", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(envio, "INTERVALO_ENTRE_ENVIOS_S", 0)


@pytest.fixture
def telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT_ID)


class Resposta:
    def __init__(self, dados=None, texto=""):
        self._dados, self.text = dados, texto

    def json(self):
        return self._dados

    def raise_for_status(self):
        pass


def test_negrita_de_whatsapp_pasa_a_html():
    assert envio.para_html_telegram("🥇 *Piatã* — nota 8,5/10") == "🥇 <b>Piatã</b> — nota 8,5/10"


def test_caracteres_especiales_se_escapan():
    # Un '<' o '&' sin escapar haría que Telegram rechace todo el mensaje
    assert envio.para_html_telegram("maré < 0,5 m & vento") == "maré &lt; 0,5 m &amp; vento"


def test_sin_ningun_canal_falla(monkeypatch):
    with pytest.raises(RuntimeError, match="Nenhum canal"):
        envio.enviar("Teste")


def test_canal_incompleto_no_cuenta(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)     # falta el chat_id
    with pytest.raises(RuntimeError, match="Nenhum canal"):
        envio.enviar("Teste")


def test_telegram_envia_html_al_chat(monkeypatch, telegram):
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


def test_rechazo_de_telegram_no_filtra_el_token(monkeypatch, caplog, telegram):
    monkeypatch.setattr(envio.requests, "post", lambda *a, **k: Resposta(
        {"ok": False, "error_code": 400, "description": f"Bad Request: chat not found {TOKEN}"}))
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError, match="Telegram"):
        envio.enviar("Teste")
    assert "chat not found" in caplog.text     # el motivo sí aparece...
    assert TOKEN not in caplog.text            # ...el token no
    assert "AAFake" not in caplog.text


def test_error_de_red_no_filtra_el_token(monkeypatch, caplog, telegram):
    def post_que_falla(url, **kwargs):
        raise envio.requests.ConnectionError(f"Max retries exceeded with url: {url}")

    monkeypatch.setattr(envio.requests, "post", post_que_falla)
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as erro:
        envio.enviar("Teste")
    assert TOKEN not in caplog.text
    # Ningún error de la cadena (lo que imprime el traceback) puede traer el token
    atual = erro.value
    while atual is not None:
        assert TOKEN not in str(atual)
        atual = atual.__cause__ or (None if atual.__suppress_context__ else atual.__context__)


def test_si_un_canal_falla_el_otro_se_envia_igual(monkeypatch, telegram):
    monkeypatch.setenv("CALLMEBOT_APIKEY", APIKEY)
    monkeypatch.setenv("WHATSAPP_PHONE", TELEFONE)
    monkeypatch.setattr(envio.requests, "get", lambda *a, **k: Resposta(texto="<p>APIKey is invalid</p>"))
    telegram_enviados = []
    monkeypatch.setattr(envio.requests, "post",
                        lambda url, **k: telegram_enviados.append(k) or Resposta({"ok": True, "result": {}}))

    with pytest.raises(RuntimeError, match="WhatsApp"):
        envio.enviar("Teste")
    assert len(telegram_enviados) == 1     # Telegram salió aunque WhatsApp falló
