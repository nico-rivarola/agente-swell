"""
Envío de mensajes. Todo lo que es "canal" vive acá: para agregar o quitar
un canal se toca SOLO este archivo.

Canales (se usa cada uno que tenga sus secrets configurados):
  - WhatsApp vía CallMeBot  → CALLMEBOT_APIKEY + WHATSAPP_PHONE
  - Telegram (Bot API)      → TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID

Credenciales: vienen de variables de entorno (GitHub Secrets), nunca del código.
Con --teste el mensaje se imprime en vez de enviarse; sin ningún canal, falla.

Utilidad para descubrir tu chat_id (después de mandarle /start al bot):
    TELEGRAM_BOT_TOKEN=... python envio.py --chat-id
"""
import html
import logging
import os
import re
import sys
import time

import requests

URL_CALLMEBOT = "https://api.callmebot.com/whatsapp.php"
URL_TELEGRAM = "https://api.telegram.org/bot{token}/{metodo}"
INTERVALO_ENTRE_ENVIOS_S = 5   # no saturar el bot gratuito de CallMeBot

_ultimo_envio = 0.0

log = logging.getLogger(__name__)


def resposta_sanitizada(html_bruto, *segredos, limite=400):
    """Texto de la respuesta, legible y SIN datos sensibles (el log es público).

    1. Quita etiquetas HTML y espacios de más.
    2. Borra los secretos literales (apikey, teléfono, token).
    3. Por las dudas, tapa cualquier secuencia de 6+ dígitos (otro formato del número).
    """
    texto = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html_bruto, flags=re.S | re.I)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    for segredo in segredos:
        if segredo:
            texto = texto.replace(segredo, "***").replace(segredo.lstrip("+"), "***")
    texto = re.sub(r"\d{6,}", "***", texto)
    return texto if limite is None else texto[:limite]


def para_html_telegram(texto):
    """Convierte el formato de WhatsApp (*negrita*) al HTML de Telegram.

    Por qué HTML y no parse_mode=Markdown: en Markdown un solo '_' o '*' suelto
    hace que Telegram rechace TODO el mensaje (error 400). En HTML basta con
    escapar &, < y >, y después marcar las negritas.
    """
    seguro = html.escape(texto, quote=False)
    return re.sub(r"\*([^*\n]+)\*", r"<b>\1</b>", seguro)


# ---------------------------------------------------------------- canales

def _canais_configurados():
    """Lista de (nombre, función) de los canales que tienen sus dos secrets."""
    canais = []
    if os.environ.get("CALLMEBOT_APIKEY") and os.environ.get("WHATSAPP_PHONE"):
        canais.append(("WhatsApp", _enviar_whatsapp))
    if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        canais.append(("Telegram", _enviar_telegram))
    return canais


def _enviar_whatsapp(texto):
    global _ultimo_envio
    apikey = os.environ["CALLMEBOT_APIKEY"]
    telefone = os.environ["WHATSAPP_PHONE"]

    espera = INTERVALO_ENTRE_ENVIOS_S - (time.monotonic() - _ultimo_envio)
    if espera > 0:
        time.sleep(espera)

    try:
        # params=: requests codifica el texto (espacios, acentos, emojis) en la URL
        r = requests.get(URL_CALLMEBOT,
                         params={"phone": telefone, "text": texto, "apikey": apikey},
                         timeout=30)
        r.raise_for_status()
    except requests.RequestException as erro:
        # ⚠️ SEGURIDAD: NO imprimimos `erro`. Su texto incluye la URL completa,
        # con tu apikey y tu teléfono. Como el repo es público, los logs de
        # Actions también lo son. "from None" corta la cadena del error original.
        raise RuntimeError(f"Falha ao enviar WhatsApp ({type(erro).__name__})") from None

    # CallMeBot responde 200 incluso cuando rechaza: hay que leer la página.
    # La página de éxito repite TU mensaje ("Text to send: ..."), así que lo
    # sacamos antes de buscar palabras de error (evita falsos positivos).
    pagina = resposta_sanitizada(r.text, apikey, telefone, limite=None)
    eco = resposta_sanitizada(texto, limite=None)
    for variante in (eco, eco.replace(" ", "%0A")):
        pagina = pagina.replace(variante, "[mensagem]")
    achado = re.search(r"error|invalid", pagina, flags=re.I)
    if achado:
        trecho = pagina[max(0, achado.start() - 150): achado.end() + 150]
        log.warning("Resposta do CallMeBot (trecho sanitizado): %s", trecho)
        raise RuntimeError("CallMeBot recusou a mensagem (verifique apikey e telefone)")

    _ultimo_envio = time.monotonic()


def _chamar_telegram(metodo, token, **kwargs):
    """POST a la Bot API. Devuelve el 'result' o lanza RuntimeError sin el token.

    ⚠️ El token va DENTRO de la URL (api.telegram.org/bot<TOKEN>/...), así que
    igual que con CallMeBot nunca se imprime el error original de requests.
    """
    try:
        r = requests.post(URL_TELEGRAM.format(token=token, metodo=metodo),
                          timeout=30, **kwargs)
        dados = r.json()
    except (requests.RequestException, ValueError) as erro:
        raise RuntimeError(f"Falha ao chamar o Telegram ({type(erro).__name__})") from None

    # A diferencia de CallMeBot, Telegram es una API "honesta": responde JSON
    # con ok=false y una descripción clara (ej. "chat not found").
    if not dados.get("ok"):
        motivo = resposta_sanitizada(str(dados.get("description", "")), token)
        log.warning("Telegram recusou (%s): %s", dados.get("error_code"), motivo)
        raise RuntimeError("Telegram recusou a mensagem (verifique token e chat_id)")
    return dados["result"]


def _enviar_telegram(texto):
    _chamar_telegram("sendMessage", os.environ["TELEGRAM_BOT_TOKEN"],
                     json={"chat_id": os.environ["TELEGRAM_CHAT_ID"],
                           "text": para_html_telegram(texto),
                           "parse_mode": "HTML",
                           "disable_web_page_preview": True})


# ---------------------------------------------------------------- API pública

def enviar(texto, modo_teste=False):
    """Manda por todos los canales configurados.

    Devuelve True si al menos uno envió de verdad, False si fue modo teste.
    Si un canal falla, los otros se intentan igual y al final se lanza el error
    (el workflow queda en rojo para que te enteres).
    """
    if modo_teste:
        log.info("MODO TESTE — mensagem NÃO enviada (%d caracteres)", len(texto))
        # El mensaje en sí es la SALIDA del modo teste: va a stdout con print.
        print(texto)
        print("-" * 40)
        return False

    canais = _canais_configurados()
    # Sin secrets y sin --teste: FALLAR en vez de simular en silencio.
    # Si no, el workflow sale "✅ Éxito", guarda el estado como si hubiera
    # enviado y vos nunca te enterás de que no llegó nada.
    if not canais:
        raise RuntimeError("Nenhum canal configurado: defina CALLMEBOT_APIKEY + WHATSAPP_PHONE"
                           " e/ou TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID"
                           " (Settings → Secrets and variables → Actions)")

    falhas = []
    for nome, funcao in canais:
        try:
            funcao(texto)
            log.info("%s enviado (%d caracteres)", nome, len(texto))
        except RuntimeError as erro:
            log.error("%s: %s", nome, erro)
            falhas.append(nome)

    if falhas:
        raise RuntimeError("Falha no envio por: " + ", ".join(falhas))
    return True


def descobrir_chat_id():
    """Muestra los chats que le escribieron al bot (para copiar el chat_id)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("Defina TELEGRAM_BOT_TOKEN antes (não cole o token no código).")
    atualizacoes = _chamar_telegram("getUpdates", token)
    chats = {}
    for upd in atualizacoes:
        chat = (upd.get("message") or upd.get("my_chat_member") or {}).get("chat")
        if chat:
            chats[chat["id"]] = chat.get("first_name") or chat.get("title") or "?"
    if not chats:
        print("Nenhuma mensagem encontrada. Mande /start para o bot e rode de novo.")
    for chat_id, nome in chats.items():
        print(f"chat_id = {chat_id}   ({nome})")


if __name__ == "__main__":
    if "--chat-id" in sys.argv:
        descobrir_chat_id()
    else:
        print(__doc__)
