"""
Envío de mensajes por Telegram (Bot API oficial, gratis).

Todo lo que es "canal" vive acá: para cambiar de canal se toca SOLO este archivo.

Credenciales: vienen de variables de entorno (GitHub Secrets), nunca del código:
    TELEGRAM_BOT_TOKEN  → lo da @BotFather
    TELEGRAM_CHAT_ID    → tu chat (ver abajo)
Con --teste el mensaje se imprime en vez de enviarse; sin credenciales, falla.

Utilidad para descubrir tu chat_id (después de mandarle /start al bot):
    $env:TELEGRAM_BOT_TOKEN="..."; python envio.py --chat-id
"""
import html
import logging
import os
import re
import sys

import requests

URL_TELEGRAM = "https://api.telegram.org/bot{token}/{metodo}"

log = logging.getLogger(__name__)


def sem_segredos(texto, *segredos, limite=400):
    """Texto apto para el log (que es PÚBLICO): sin secretos y con largo acotado."""
    for segredo in segredos:
        if segredo:
            texto = texto.replace(segredo, "***")
    return texto[:limite]


def para_html_telegram(texto):
    """Convierte las negritas de relatorio.py (*texto*) al HTML de Telegram.

    Por qué HTML y no parse_mode=Markdown: en Markdown un solo '_' o '*' suelto
    hace que Telegram rechace TODO el mensaje (error 400). En HTML basta con
    escapar &, < y >, y después marcar las negritas.
    """
    seguro = html.escape(texto, quote=False)
    return re.sub(r"\*([^*\n]+)\*", r"<b>\1</b>", seguro)


def _chamar_telegram(metodo, token, **kwargs):
    """POST a la Bot API. Devuelve el 'result' o lanza RuntimeError sin el token.

    ⚠️ El token va DENTRO de la URL (api.telegram.org/bot<TOKEN>/...). Por eso
    nunca imprimimos el error original de requests (su texto trae la URL) y
    usamos "from None" para cortar la cadena del error en el traceback.
    """
    try:
        r = requests.post(URL_TELEGRAM.format(token=token, metodo=metodo),
                          timeout=30, **kwargs)
        dados = r.json()
    except (requests.RequestException, ValueError) as erro:
        raise RuntimeError(f"Falha ao chamar o Telegram ({type(erro).__name__})") from None

    # Telegram responde JSON con ok=false y una descripción clara
    # (ej. "chat not found"), así que no hace falta raise_for_status.
    if not dados.get("ok"):
        motivo = sem_segredos(str(dados.get("description", "")), token)
        log.warning("Telegram recusou (%s): %s", dados.get("error_code"), motivo)
        raise RuntimeError("Telegram recusou a mensagem (verifique token e chat_id)")
    return dados["result"]


def enviar(texto, modo_teste=False):
    """Devuelve True si envió de verdad, False si fue modo teste."""
    if modo_teste:
        log.info("MODO TESTE — mensagem NÃO enviada (%d caracteres)", len(texto))
        # El mensaje en sí es la SALIDA del modo teste: va a stdout con print.
        print(texto)
        print("-" * 40)
        return False

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    # Sin secrets y sin --teste: FALLAR en vez de simular en silencio.
    # Si no, el workflow sale "✅ Éxito", guarda el estado como si hubiera
    # enviado y vos nunca te enterás de que no llegó nada.
    faltando = [n for n, v in [("TELEGRAM_BOT_TOKEN", token),
                               ("TELEGRAM_CHAT_ID", chat_id)] if not v]
    if faltando:
        raise RuntimeError("Secret não configurado: " + ", ".join(faltando)
                           + " (Settings → Secrets and variables → Actions)")

    _chamar_telegram("sendMessage", token,
                     json={"chat_id": chat_id,
                           "text": para_html_telegram(texto),
                           "parse_mode": "HTML",
                           "disable_web_page_preview": True})
    log.info("Telegram enviado (%d caracteres)", len(texto))
    return True


def descobrir_chat_id():
    """Muestra los chats que le escribieron al bot (para copiar el chat_id)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("Defina TELEGRAM_BOT_TOKEN antes (não cole o token no código).")
    chats = {}
    for upd in _chamar_telegram("getUpdates", token):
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
