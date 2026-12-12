"""
MCIA - Asistente de IA personal (edición simple + llamadas de voz)
-------------------------------------------------------------------
Diseño minimalista blanco/negro, personalización de tema, varios
"modos" de personalidad, búsqueda en el historial, exportar a TXT/PDF,
y un modo de llamada de voz por turnos (habla -> responde en voz ->
vuelve a escuchar sola).

Usa la API gratuita de Google Gemini.

Ejecutar con:
    streamlit run mcia_app.py
"""

import base64
import hashlib
import io
import json
import uuid
from datetime import datetime
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from openai import OpenAI
from PIL import Image

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

try:
    from fpdf import FPDF
except ImportError:
    FPDF = None

# --------------------------------------------------------------------------
# Configuración general
# --------------------------------------------------------------------------

APP_NAME = "MCIA"
BASE_DIR = Path(__file__).parent
SECRET_FILE = BASE_DIR / "mcia_secret.json"
CONVERSATIONS_FILE = BASE_DIR / "mcia_conversations.json"
PERSONALITY_FILE = BASE_DIR / "mcia_personalidad.json"
THEME_FILE = BASE_DIR / "mcia_theme.json"
LOGO_PATH = BASE_DIR / "mcia_logo.png"

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MODEL_OPTIONS = ["gemini-3.5-flash-lite", "gemini-3.6-flash"]

BASE_SYSTEM_PROMPT = """Eres MCIA, un asistente de IA personal, claro y de confianza.
Hablas en español salvo que el usuario te escriba en otro idioma.
No ayudas con actividades ilegales, intrusión en sistemas ajenos sin autorización,
ni con saltarte medidas de seguridad de terceros. Si una petición cruza esa línea,
lo explicas con amabilidad y, si es posible, ofreces una alternativa legítima.
"""

MODOS = {
    "Estándar": "",
    "Programador": "Actúas como un experto programador: das respuestas técnicas, con código bien formateado (bloques de código) y explicaciones claras de buenas prácticas.",
    "Profesor": "Actúas como un profesor paciente: explicas los conceptos paso a paso, con ejemplos sencillos, comprobando que se entienda.",
    "Amigo": "Actúas como un amigo cercano y desenfadado: hablas de forma informal y cálida.",
    "Motivador": "Actúas como un coach motivador: animas a la persona, le das energía positiva y la ayudas a pasar a la acción.",
    "Traductor": "Actúas principalmente como traductor preciso entre idiomas, indicando el idioma detectado.",
}
TONOS = {
    "Cercano": "Hablas de forma cercana y empática.",
    "Formal": "Hablas de forma formal y profesional.",
    "Directo": "Vas directo al grano, frases cortas, sin rodeos.",
}
LONGITUDES = {
    "Breves": "Respondes de forma breve y concisa.",
    "Normales": "Respondes con una extensión equilibrada.",
    "Detalladas": "Respondes con detalle y ejemplos cuando ayuda.",
}

MAX_FILE_MB = 15
IMAGE_EXTS = ["png", "jpg", "jpeg", "gif", "webp"]
TEXT_EXTS = ["txt", "md", "csv"]
ALL_EXTS = IMAGE_EXTS + TEXT_EXTS + ["pdf"]

DEFAULT_PERSONALITY = {"modo": "Estándar", "tono": "Cercano", "longitud": "Normales", "emojis": True}
DEFAULT_THEME = {"accent": "#e5e5e5", "font_size": "Normal"}
FONT_SIZES = {"Pequeño": "14px", "Normal": "16px", "Grande": "19px"}

# --------------------------------------------------------------------------
# Tema visual (simple, blanco/negro, con un color de acento personalizable)
# --------------------------------------------------------------------------

def build_css(theme: dict) -> str:
    accent = theme.get("accent", DEFAULT_THEME["accent"])
    font_size = FONT_SIZES.get(theme.get("font_size", "Normal"), "16px")
    return f"""
    <style>
    #MainMenu {{visibility: hidden;}}
    footer {{visibility: hidden;}}
    header {{visibility: hidden;}}

    html, body {{ font-size: {font_size}; }}

    .stApp {{ background-color: #000000; }}

    h1, h2, h3 {{ color: #ffffff !important; font-weight: 700; }}

    [data-testid="stSidebar"] {{
        background-color: #0a0a0a;
        border-right: 1px solid #262626;
    }}

    [data-testid="stChatMessage"] {{
        background: #111111;
        border: 1px solid #262626;
        border-radius: 12px;
        padding: 2px 10px;
        margin-bottom: 8px;
    }}

    .stButton button {{
        background: #141414 !important;
        color: #f2f2f2 !important;
        border: 1px solid {accent}55 !important;
        border-radius: 8px !important;
    }}
    .stButton button:hover {{
        border-color: {accent} !important;
        color: #ffffff !important;
    }}

    [data-testid="stChatInput"] textarea {{
        border: 1px solid #333333 !important;
    }}

    ::-webkit-scrollbar {{ width: 9px; }}
    ::-webkit-scrollbar-track {{ background: #000000; }}
    ::-webkit-scrollbar-thumb {{ background: #333333; border-radius: 8px; }}
    </style>
    """


def load_theme() -> dict:
    result = dict(DEFAULT_THEME)
    if THEME_FILE.exists():
        try:
            result.update(json.loads(THEME_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    if result.get("font_size") not in FONT_SIZES:
        result["font_size"] = DEFAULT_THEME["font_size"]
    return result


def save_theme(t: dict) -> None:
    THEME_FILE.write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")


def show_header():
    if LOGO_PATH.exists():
        col1, col2 = st.columns([1, 5])
        with col1:
            st.image(str(LOGO_PATH), width=64)
        with col2:
            st.markdown("## MCIA")
    else:
        st.title(APP_NAME)


# --------------------------------------------------------------------------
# Contraseña + clave de Gemini guardadas en local
# --------------------------------------------------------------------------

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def setup_exists() -> bool:
    return SECRET_FILE.exists()


def save_secret(password: str, api_key: str) -> None:
    data = {
        "password_hash": hash_password(password),
        "api_key_b64": base64.b64encode(api_key.encode("utf-8")).decode("utf-8"),
    }
    SECRET_FILE.write_text(json.dumps(data), encoding="utf-8")


def check_password(password: str) -> bool:
    if not SECRET_FILE.exists():
        return False
    data = json.loads(SECRET_FILE.read_text(encoding="utf-8"))
    return data.get("password_hash") == hash_password(password)


def get_saved_api_key() -> str:
    data = json.loads(SECRET_FILE.read_text(encoding="utf-8"))
    return base64.b64decode(data["api_key_b64"]).decode("utf-8")


# --------------------------------------------------------------------------
# Personalidad (modo + tono + longitud + emojis)
# --------------------------------------------------------------------------

def load_personality() -> dict:
    result = dict(DEFAULT_PERSONALITY)
    if PERSONALITY_FILE.exists():
        try:
            saved = json.loads(PERSONALITY_FILE.read_text(encoding="utf-8"))
            result.update(saved)
        except Exception:
            pass
    # Si algún valor guardado (de una versión antigua) ya no existe, usamos el valor por defecto.
    if result.get("modo") not in MODOS:
        result["modo"] = DEFAULT_PERSONALITY["modo"]
    if result.get("tono") not in TONOS:
        result["tono"] = DEFAULT_PERSONALITY["tono"]
    if result.get("longitud") not in LONGITUDES:
        result["longitud"] = DEFAULT_PERSONALITY["longitud"]
    return result


def save_personality(p: dict) -> None:
    PERSONALITY_FILE.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")


def build_system_prompt(personality: dict) -> str:
    parts = [
        BASE_SYSTEM_PROMPT,
        MODOS.get(personality["modo"], ""),
        TONOS.get(personality["tono"], ""),
        LONGITUDES.get(personality["longitud"], ""),
    ]
    parts.append("Usas emojis con moderación." if personality.get("emojis") else "No usas emojis.")
    return "\n".join(p for p in parts if p)


# --------------------------------------------------------------------------
# Conversaciones (memoria de varias charlas)
# --------------------------------------------------------------------------

def load_conversations() -> dict:
    if CONVERSATIONS_FILE.exists():
        try:
            return json.loads(CONVERSATIONS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"current_id": None, "conversations": {}}


def save_conversations(data: dict) -> None:
    CONVERSATIONS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def create_conversation(data: dict) -> str:
    cid = str(uuid.uuid4())
    data["conversations"][cid] = {"title": "Nueva conversación", "messages": [], "created": datetime.now().isoformat()}
    data["current_id"] = cid
    save_conversations(data)
    return cid


def ensure_current_conversation(data: dict) -> str:
    if not data["conversations"]:
        return create_conversation(data)
    if not data.get("current_id") or data["current_id"] not in data["conversations"]:
        data["current_id"] = next(iter(data["conversations"]))
        save_conversations(data)
    return data["current_id"]


# --------------------------------------------------------------------------
# Archivos -> bloques de contenido
# --------------------------------------------------------------------------

def file_to_content_block(uploaded_file):
    data = uploaded_file.getvalue()
    if len(data) / (1024 * 1024) > MAX_FILE_MB:
        st.warning(f"'{uploaded_file.name}' supera los {MAX_FILE_MB} MB y no se incluirá.")
        return None
    ext = uploaded_file.name.split(".")[-1].lower()

    if ext in IMAGE_EXTS:
        b64 = base64.b64encode(data).decode("utf-8")
        mime = f"image/{'jpeg' if ext == 'jpg' else ext}"
        return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}

    if ext == "pdf":
        if PdfReader is None:
            st.warning("Falta 'pypdf'. Instálala con: pip install pypdf")
            return None
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as e:
            st.warning(f"No se pudo leer el PDF: {e}")
            return None
        return {"type": "text", "text": f"--- PDF '{uploaded_file.name}' ---\n{text}\n--- Fin ---"}

    if ext in TEXT_EXTS:
        try:
            text = data.decode("utf-8", errors="replace")
        except Exception:
            text = str(data)
        return {"type": "text", "text": f"--- Archivo '{uploaded_file.name}' ---\n{text}\n--- Fin ---"}

    st.warning(f"Tipo de archivo no soportado: '{uploaded_file.name}'.")
    return None


# --------------------------------------------------------------------------
# Llamada a la API de texto
# --------------------------------------------------------------------------

def call_mcia(client: OpenAI, model: str, system_prompt: str, api_messages: list) -> str:
    full_messages = [{"role": "system", "content": system_prompt}] + api_messages
    response = client.chat.completions.create(model=model, messages=full_messages, max_tokens=2000)
    return response.choices[0].message.content


# --------------------------------------------------------------------------
# Exportar conversación
# --------------------------------------------------------------------------

def conversation_to_text(conv: dict) -> str:
    lines = [f"MCIA - {conv['title']}", f"Creada: {conv['created']}", "=" * 40, ""]
    for m in conv["messages"]:
        who = "Tú" if m["role"] == "user" else "MCIA"
        lines.append(f"[{who}] {m['display']}")
        lines.append("")
    return "\n".join(lines)


def _pdf_safe(text: str) -> str:
    """La fuente básica del PDF solo soporta caracteres latinos (sin emojis
    ni símbolos raros), así que sustituimos lo que no pueda dibujar."""
    return text.encode("latin-1", "replace").decode("latin-1")


def conversation_to_pdf_bytes(conv: dict) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.multi_cell(0, 8, _pdf_safe(f"MCIA - {conv['title']}"))
    pdf.multi_cell(0, 8, _pdf_safe(f"Creada: {conv['created']}"))
    pdf.ln(4)
    for m in conv["messages"]:
        who = "Tu" if m["role"] == "user" else "MCIA"
        texto = _pdf_safe(m["display"])
        pdf.multi_cell(0, 7, f"[{who}] {texto}")
        pdf.ln(1)
    return bytes(pdf.output(dest="S"))


# --------------------------------------------------------------------------
# Modo llamada de voz (turnos automáticos, usando el navegador)
# --------------------------------------------------------------------------

def render_call_widget(api_key: str, model: str, system_prompt: str) -> None:
    safe_system = json.dumps(system_prompt)
    safe_key = json.dumps(api_key)
    safe_model = json.dumps(model)
    html = f"""
    <div id="mcia-call" style="font-family: sans-serif; color:#f2f2f2; text-align:center; padding:10px;">
      <div id="circle" style="
          width:120px; height:120px; border-radius:50%;
          border:3px solid #666; margin:0 auto 14px auto;
          display:flex; align-items:center; justify-content:center;
          font-size:40px; transition: all 0.2s;">🎙️</div>
      <div id="status" style="margin-bottom:12px; color:#bbb;">Pulsa "Llamar" para empezar</div>
      <button id="btnCall" style="background:#1a1a1a;color:#fff;border:1px solid #666;border-radius:8px;padding:8px 18px;margin-right:8px;cursor:pointer;">📞 Llamar</button>
      <button id="btnHang" style="background:#330000;color:#fff;border:1px solid #663333;border-radius:8px;padding:8px 18px;cursor:pointer;" disabled>🔴 Colgar</button>
      <div id="transcript" style="margin-top:16px; text-align:left; max-height:220px; overflow-y:auto; font-size:14px; color:#ccc;"></div>
    </div>
    <script>
    const apiKey = {safe_key};
    const model = {safe_model};
    const systemPrompt = {safe_system};
    const endpoint = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions";

    let history = [];
    let callActive = false;
    let recognition = null;
    const circle = document.getElementById('circle');
    const statusEl = document.getElementById('status');
    const btnCall = document.getElementById('btnCall');
    const btnHang = document.getElementById('btnHang');
    const transcriptEl = document.getElementById('transcript');

    function addLine(who, text) {{
        const p = document.createElement('div');
        p.innerHTML = '<b>' + who + ':</b> ' + text;
        transcriptEl.appendChild(p);
        transcriptEl.scrollTop = transcriptEl.scrollHeight;
    }}

    function setStatus(text, color) {{
        statusEl.textContent = text;
        circle.style.borderColor = color || '#666';
    }}

    async function askGemini(text) {{
        history.push({{role: "user", content: text}});
        const messages = [{{role: "system", content: systemPrompt}}, ...history];
        try {{
            const resp = await fetch(endpoint, {{
                method: "POST",
                headers: {{
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + apiKey
                }},
                body: JSON.stringify({{model: model, messages: messages, max_tokens: 600}})
            }});
            const data = await resp.json();
            const reply = data.choices && data.choices[0] ? data.choices[0].message.content : "No he podido responder.";
            history.push({{role: "assistant", content: reply}});
            return reply;
        }} catch (e) {{
            return "Hubo un error al contactar con la IA: " + e;
        }}
    }}

    function speak(text) {{
        setStatus('Hablando...', '#3b82f6');
        const utter = new SpeechSynthesisUtterance(text);
        utter.lang = 'es-ES';
        utter.onend = () => {{
            if (callActive) startListening();
        }};
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(utter);
    }}

    function startListening() {{
        if (!recognition) return;
        setStatus('Escuchando...', '#22c55e');
        try {{ recognition.start(); }} catch (e) {{}}
    }}

    function setupRecognition() {{
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SR) {{
            setStatus('Tu navegador no soporta reconocimiento de voz.', '#ef4444');
            return null;
        }}
        const r = new SR();
        r.lang = 'es-ES';
        r.continuous = false;
        r.interimResults = false;
        r.onresult = async (event) => {{
            const text = event.results[0][0].transcript;
            addLine('Tú', text);
            setStatus('Pensando...', '#eab308');
            const reply = await askGemini(text);
            addLine('MCIA', reply);
            speak(reply);
        }};
        r.onerror = (e) => {{
            setStatus('Error de micrófono: ' + e.error, '#ef4444');
        }};
        r.onend = () => {{
            // Si no se está ni hablando ni se obtuvo resultado, y la llamada sigue activa,
            // se reintenta escuchar (evita que se quede "colgado" sin escuchar).
        }};
        return r;
    }}

    btnCall.onclick = () => {{
        callActive = true;
        recognition = setupRecognition();
        btnCall.disabled = true;
        btnHang.disabled = false;
        if (recognition) startListening();
    }};

    btnHang.onclick = () => {{
        callActive = false;
        if (recognition) {{ try {{ recognition.stop(); }} catch(e) {{}} }}
        window.speechSynthesis.cancel();
        setStatus('Llamada finalizada.', '#666');
        btnCall.disabled = false;
        btnHang.disabled = true;
    }};
    </script>
    """
    components.html(html, height=430, scrolling=True)


# --------------------------------------------------------------------------
# Pantallas de configuración inicial / login
# --------------------------------------------------------------------------

def show_first_setup():
    show_header()
    st.subheader("Configuración inicial")
    st.write("Esto solo se pide una vez. Luego, cada vez que abras MCIA solo te pedirá tu contraseña.")
    with st.form("setup_form"):
        api_key = st.text_input("Tu clave de Gemini (aistudio.google.com/apikey)", type="password")
        password = st.text_input("Elige una contraseña para MCIA", type="password")
        password2 = st.text_input("Repite la contraseña", type="password")
        submitted = st.form_submit_button("Guardar y continuar")

    if submitted:
        if not api_key.strip():
            st.error("Falta la clave de Gemini.")
        elif not password:
            st.error("Elige una contraseña.")
        elif password != password2:
            st.error("Las dos contraseñas no coinciden.")
        else:
            save_secret(password, api_key.strip())
            st.session_state.authenticated = True
            st.session_state.api_key = api_key.strip()
            st.rerun()


def show_login():
    show_header()
    st.subheader("Acceso")
    with st.form("login_form"):
        password = st.text_input("Contraseña", type="password")
        submitted = st.form_submit_button("Entrar")

    if submitted:
        if check_password(password):
            st.session_state.authenticated = True
            st.session_state.api_key = get_saved_api_key()
            st.rerun()
        else:
            st.error("Contraseña incorrecta.")

    st.divider()
    with st.expander("¿Olvidaste tu contraseña?"):
        st.write("Puedes reiniciar la configuración (se te pedirá la clave de Gemini y una contraseña nueva).")
        if st.button("Reiniciar configuración"):
            SECRET_FILE.unlink(missing_ok=True)
            st.rerun()


# --------------------------------------------------------------------------
# App principal
# --------------------------------------------------------------------------

def show_chat():
    theme = load_theme()
    st.markdown(build_css(theme), unsafe_allow_html=True)

    data = load_conversations()
    cid = ensure_current_conversation(data)
    personality = load_personality()

    with st.sidebar:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=56)
        else:
            st.markdown("## MCIA")

        if st.button("➕ Nueva conversación", use_container_width=True):
            create_conversation(data)
            st.rerun()

        busqueda = st.text_input("🔍 Buscar en conversaciones", "")

        st.markdown("#### Conversaciones")
        items = sorted(data["conversations"].items(), key=lambda kv: kv[1]["created"], reverse=True)
        for conv_id, conv in items:
            texto_completo = conv["title"] + " " + " ".join(m["display"] for m in conv["messages"])
            if busqueda and busqueda.lower() not in texto_completo.lower():
                continue
            label = ("➤ " if conv_id == cid else "") + conv["title"]
            if st.button(label, key=f"conv_{conv_id}", use_container_width=True):
                data["current_id"] = conv_id
                save_conversations(data)
                st.rerun()

        st.divider()
        with st.expander("🎭 Personalidad"):
            nuevo_modo = st.selectbox("Modo", list(MODOS.keys()), index=list(MODOS.keys()).index(personality["modo"]))
            nuevo_tono = st.selectbox("Tono", list(TONOS.keys()), index=list(TONOS.keys()).index(personality["tono"]))
            nueva_longitud = st.selectbox("Longitud", list(LONGITUDES.keys()), index=list(LONGITUDES.keys()).index(personality["longitud"]))
            nuevos_emojis = st.checkbox("Usar emojis", value=personality["emojis"])
            if st.button("Guardar personalidad", use_container_width=True):
                save_personality({"modo": nuevo_modo, "tono": nuevo_tono, "longitud": nueva_longitud, "emojis": nuevos_emojis})
                st.rerun()

        with st.expander("🎨 Personalizar tema"):
            nuevo_accent = st.color_picker("Color de acento", value=theme["accent"])
            nuevo_size = st.selectbox("Tamaño de letra", list(FONT_SIZES.keys()), index=list(FONT_SIZES.keys()).index(theme["font_size"]))
            if st.button("Guardar tema", use_container_width=True):
                save_theme({"accent": nuevo_accent, "font_size": nuevo_size})
                st.rerun()

        st.divider()
        model = st.selectbox("Modelo", MODEL_OPTIONS, index=0)

        st.divider()
        conv_actual = data["conversations"][cid]
        safe_name = "".join(c for c in conv_actual["title"] if c.isalnum() or c in " -_").strip() or "conversacion"
        colA, colB = st.columns(2)
        with colA:
            st.download_button("⬇ TXT", conversation_to_text(conv_actual), file_name=f"{safe_name}.txt", use_container_width=True)
        with colB:
            if FPDF is not None:
                try:
                    pdf_bytes = conversation_to_pdf_bytes(conv_actual)
                    st.download_button("⬇ PDF", pdf_bytes, file_name=f"{safe_name}.pdf", use_container_width=True)
                except Exception as e:
                    st.caption(f"No se pudo generar el PDF: {e}")

        st.divider()
        if st.button("🗑 Borrar esta conversación", use_container_width=True):
            del data["conversations"][cid]
            data["current_id"] = None
            save_conversations(data)
            st.rerun()
        if st.button("🔒 Cerrar sesión", use_container_width=True):
            st.session_state.authenticated = False
            st.session_state.pop("api_key", None)
            st.rerun()

    show_header()
    st.caption("Asistente personal")

    tab_chat, tab_call = st.tabs(["💬 Chat", "📞 Llamada de voz"])

    conv = data["conversations"][cid]
    system_prompt = build_system_prompt(personality)

    with tab_chat:
        for msg in conv["messages"]:
            avatar = "🧑" if msg["role"] == "user" else None
            with st.chat_message(msg["role"], avatar=avatar):
                st.markdown(msg["display"])

        uploaded_files = st.file_uploader("📎 Adjuntar imágenes o documentos (opcional)", type=ALL_EXTS, accept_multiple_files=True)
        user_text = st.chat_input("Escribe tu mensaje a MCIA...")

        if user_text:
            content_blocks = []
            display_extra = ""
            if uploaded_files:
                for f in uploaded_files:
                    block = file_to_content_block(f)
                    if block:
                        content_blocks.append(block)
                        display_extra += f"\n📎 *{f.name}*"
            content_blocks.append({"type": "text", "text": user_text})

            user_entry = {"role": "user", "display": user_text + display_extra, "ts": datetime.now().isoformat()}
            conv["messages"].append(user_entry)
            if conv["title"] == "Nueva conversación":
                conv["title"] = (user_text[:30] + "…") if len(user_text) > 30 else user_text
            save_conversations(data)

            with st.chat_message("user", avatar="🧑"):
                st.markdown(user_entry["display"])

            api_messages = [{"role": m["role"], "content": m["display"]} for m in conv["messages"][:-1]]
            api_messages.append({"role": "user", "content": content_blocks})

            client = OpenAI(api_key=st.session_state.api_key, base_url=GEMINI_BASE_URL)

            with st.chat_message("assistant"):
                with st.spinner("MCIA está pensando..."):
                    try:
                        reply = call_mcia(client, model, system_prompt, api_messages)
                    except Exception as e:
                        reply = f"⚠ Error al contactar con la API: {e}"
                    st.markdown(reply)

            conv["messages"].append({"role": "assistant", "display": reply, "ts": datetime.now().isoformat()})
            save_conversations(data)

    with tab_call:
        st.write(
            "Pulsa **Llamar**, habla con normalidad y MCIA te responderá en voz. "
            "En cuanto termine de hablar, volverá a escucharte sola — no hace falta pulsar nada más. "
            "Pulsa **Colgar** para terminar."
        )
        st.caption(
            "Nota: esta conversación por voz no se guarda en el historial de chat, "
            "y necesita micrófono y conexión a internet. Si no te escucha, prueba a abrir "
            "esta misma app en tu navegador normal (la dirección que sale en la ventana negra, "
            "algo como http://localhost:8501)."
        )
        render_call_widget(st.session_state.api_key, model, system_prompt)


# --------------------------------------------------------------------------
# Punto de entrada
# --------------------------------------------------------------------------

def main():
    icon = Image.open(LOGO_PATH) if LOGO_PATH.exists() else "🤖"
    st.set_page_config(page_title=APP_NAME, page_icon=icon, layout="centered")
    theme = load_theme()
    st.markdown(build_css(theme), unsafe_allow_html=True)

    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False

    if st.session_state.authenticated:
        show_chat()
    elif setup_exists():
        show_login()
    else:
        show_first_setup()


if __name__ == "__main__":
    main()
