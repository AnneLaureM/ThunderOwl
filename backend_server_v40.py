"""
Agent Mail IA — Backend v3.0 (simplifié)
Un seul mail à la fois. Pas de SMTP en dur — l'envoi se fait via Thunderbird natif.
Le backend ne fait QUE parler à Ollama pour générer/affiner un brouillon.

Lancer en LOCAL  : uvicorn server:app --host 127.0.0.1 --port 7860
Lancer en DISTANT : AGENT_MAIL_REMOTE=true AGENT_MAIL_TOKEN=xxx uvicorn server:app --host 0.0.0.0 --port 7860
"""
import json, os, secrets, base64, io, zipfile, re, html
from typing import List, Dict, Optional

import httpx
from fastapi import FastAPI, HTTPException, Depends, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel


import asyncio, subprocess, socket, time
from pathlib import Path as _Path

SSH_PROC = None
SSH_CONFIG = {
    "host": os.environ.get("AGENT_MAIL_SSH_HOST", ""),
    "user": os.environ.get("AGENT_MAIL_SSH_USER", ""),
    "port": int(os.environ.get("AGENT_MAIL_SSH_PORT", "22")),
    "local_port": int(os.environ.get("AGENT_MAIL_OLLAMA_TUNNEL_PORT", "7861")),
    "remote_ollama_host": os.environ.get("AGENT_MAIL_REMOTE_OLLAMA_HOST", "127.0.0.1"),
    "remote_ollama_port": int(os.environ.get("AGENT_MAIL_REMOTE_OLLAMA_PORT", "11434")),
}

def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

def _tunnel_url() -> str:
    return f"http://127.0.0.1:{SSH_CONFIG['local_port']}"

class SshConfig(BaseModel):
    host: str
    user: str
    port: int = 22
    local_port: int = 7861
    remote_ollama_host: str = "127.0.0.1"
    remote_ollama_port: int = 11434

app = FastAPI(title="Agent Mail IA", version="3.3")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ── Auth (uniquement en mode distant) ───────────────────────────────────────
API_TOKEN = os.environ.get("AGENT_MAIL_TOKEN", secrets.token_urlsafe(32))
IS_REMOTE = os.environ.get("AGENT_MAIL_REMOTE", "false").lower() == "true"
bearer    = HTTPBearer(auto_error=False)

print(f"[AgentMail] Mode : {'DISTANT' if IS_REMOTE else 'LOCAL'}")
if IS_REMOTE:
    print(f"[AgentMail] *** TOKEN : {API_TOKEN} ***")

def verify_token(creds: Optional[HTTPAuthorizationCredentials] = Security(bearer)):
    if not IS_REMOTE:
        return True
    if not creds or creds.credentials != API_TOKEN:
        raise HTTPException(401, "Token invalide")
    return True

# ── Config Ollama (modifiable via /config) ──────────────────────────────────
CONFIG = {
    "ollama_url":   os.environ.get("OLLAMA_URL",   "http://localhost:11434"),
    "ollama_model": os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct-q4_K_M"),
    "temperature":  0.35,
    "num_ctx":      8192,
}

# Conversation EN MEMOIRE pour le mail actuellement ouvert (un seul à la fois,
# pas besoin de stocker mille conversations — le scope est volontairement réduit)
CURRENT_CONVERSATION: List[Dict] = []
CURRENT_MAIL_ID: Optional[str] = None


# ── Modèles ────────────────────────────────────────────────────────────────
class Attachment(BaseModel):
    filename: str
    text_content: str = ""

class MailContext(BaseModel):
    message_id: str
    subject:    str
    sender:     str
    body:       str = ""
    attachments: List[Attachment] = []

class ChatRequest(BaseModel):
    mail:         MailContext
    user_message: str

class OllamaConfig(BaseModel):
    url:         str
    model:       str
    temperature: float = 0.35

class AttachmentExtractRequest(BaseModel):
    filename: str
    content_type: str = ""
    data_base64: str
    max_chars: int = 20000


# ── Ollama ─────────────────────────────────────────────────────────────────
async def _available_models() -> List[str]:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{CONFIG['ollama_url']}/api/tags")
        r.raise_for_status()
        return [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]

async def ensure_valid_model() -> None:
    """Évite le cas fréquent où /models fonctionne mais /chat plante car
    CONFIG['ollama_model'] pointe encore vers un modèle local absent du serveur.
    """
    models = await _available_models()
    if not models:
        raise HTTPException(502, f"Aucun modèle Ollama disponible sur {CONFIG['ollama_url']}")
    if CONFIG["ollama_model"] not in models:
        CONFIG["ollama_model"] = models[0]

async def ollama_chat(messages: List[Dict]) -> str:
    await ensure_valid_model()
    payload = {
        "model": CONFIG["ollama_model"], "messages": messages, "stream": False,
        "options": {"temperature": CONFIG["temperature"], "num_ctx": CONFIG["num_ctx"]},
    }
    try:
        async with httpx.AsyncClient(timeout=300) as c:
            r = await c.post(f"{CONFIG['ollama_url']}/api/chat", json=payload)
            if r.status_code >= 400:
                # FastAPI renverra ce détail au plugin au lieu d'un simple HTTP 500 opaque.
                detail = r.text[:1000]
                raise HTTPException(r.status_code, f"Erreur Ollama /api/chat avec le modèle '{CONFIG['ollama_model']}' sur {CONFIG['ollama_url']} : {detail}")
            data = r.json()
            return data.get("message", {}).get("content", "").strip()
    except HTTPException:
        raise
    except httpx.ConnectError as e:
        raise HTTPException(502, f"Connexion impossible à Ollama sur {CONFIG['ollama_url']} : {e}")
    except httpx.ReadTimeout:
        raise HTTPException(504, "Timeout Ollama pendant la génération")
    except Exception as e:
        raise HTTPException(500, f"Erreur génération Ollama : {type(e).__name__}: {e}")


def build_system_prompt(mail: MailContext) -> str:
    pj_text = "\n\n".join(
        f"--- {a.filename} ---\n{a.text_content[:3000]}"
        for a in mail.attachments if a.text_content
    )
    pj_section = f"\n\n=== PIÈCES JOINTES ===\n{pj_text}" if pj_text else ""

    return f"""Tu es un assistant de messagerie. Tu rédiges des réponses en français professionnel.

=== MAIL À TRAITER ===
De      : {mail.sender}
Objet   : {mail.subject}

{mail.body[:3500]}{pj_section}
=======================

RÈGLES :
- Français professionnel, naturel
- Tiens compte du contenu des pièces jointes si elles sont utiles, ou si le mail / l'utilisateur les mentionne explicitement
- Si une pièce jointe est listée mais qu'aucun texte n'a pu être extrait, n'invente pas son contenu
- Pour un brouillon : commence par "Bonjour [prénom]," et termine par "Cordialement,"
  (ne mets PAS de nom à la fin, l'utilisateur signera lui-même)
- Tu peux reformuler, raccourcir, changer de ton sur simple demande
- Réponds UNIQUEMENT avec le texte de la réponse, sans commentaire ni explication autour"""



# ── Extraction pièces jointes ──────────────────────────────────────────────
def _clean_text(text: str, max_chars: int) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:max_chars]


def _extract_pdf(data: bytes, max_chars: int) -> tuple[str, str]:
    try:
        try:
            from pypdf import PdfReader
        except Exception:
            from PyPDF2 import PdfReader
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for i, page in enumerate(reader.pages[:30]):
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            if t.strip():
                pages.append(f"--- page {i+1} ---\n{t}")
        return _clean_text("\n\n".join(pages), max_chars), "PDF text extraction"
    except Exception as e:
        return "", f"PDF extraction unavailable: {e}. Install pypdf if needed."


def _extract_docx(data: bytes, max_chars: int) -> tuple[str, str]:
    try:
        from docx import Document
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs if p.text]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return _clean_text("\n".join(parts), max_chars), "DOCX text extraction"
    except Exception as e:
        return "", f"DOCX extraction unavailable: {e}. Install python-docx if needed."


def _extract_xlsx(data: bytes, max_chars: int) -> tuple[str, str]:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        lines = []
        for ws in wb.worksheets[:10]:
            lines.append(f"--- sheet: {ws.title} ---")
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx >= 200:
                    lines.append("...[sheet truncated]...")
                    break
                vals = [str(v) for v in row if v is not None]
                if vals:
                    lines.append(" | ".join(vals))
        return _clean_text("\n".join(lines), max_chars), "XLSX text extraction"
    except Exception as e:
        return "", f"XLSX extraction unavailable: {e}. Install openpyxl if needed."


def _extract_pptx(data: bytes, max_chars: int) -> tuple[str, str]:
    try:
        from pptx import Presentation
        prs = Presentation(io.BytesIO(data))
        lines = []
        for i, slide in enumerate(prs.slides[:80]):
            slide_text = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    slide_text.append(shape.text)
            if slide_text:
                lines.append(f"--- slide {i+1} ---\n" + "\n".join(slide_text))
        return _clean_text("\n\n".join(lines), max_chars), "PPTX text extraction"
    except Exception as e:
        return "", f"PPTX extraction unavailable: {e}. Install python-pptx if needed."


def _extract_odt(data: bytes, max_chars: int) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            raw = z.read("content.xml").decode("utf-8", "ignore")
        raw = re.sub(r"<text:line-break\s*/>", "\n", raw)
        raw = re.sub(r"<[^>]+>", " ", raw)
        raw = html.unescape(raw)
        return _clean_text(raw, max_chars), "ODT XML text extraction"
    except Exception as e:
        return "", f"ODT extraction unavailable: {e}"


def extract_attachment_text(filename: str, content_type: str, data: bytes, max_chars: int) -> tuple[str, str, str]:
    name = (filename or "").lower()
    ctype = (content_type or "").lower()

    if ctype.startswith("text/") or name.endswith((".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".log", ".py", ".js", ".ts", ".css")):
        for enc in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                return _clean_text(data.decode(enc), max_chars), "ok", f"Text decoded as {enc}"
            except Exception:
                pass
        return "", "error", "Unable to decode text attachment"

    if name.endswith(".pdf") or ctype == "application/pdf":
        text, note = _extract_pdf(data, max_chars)
        return text, "ok" if text else "empty", note

    if name.endswith(".docx"):
        text, note = _extract_docx(data, max_chars)
        return text, "ok" if text else "empty", note

    if name.endswith(".xlsx"):
        text, note = _extract_xlsx(data, max_chars)
        return text, "ok" if text else "empty", note

    if name.endswith(".pptx"):
        text, note = _extract_pptx(data, max_chars)
        return text, "ok" if text else "empty", note

    if name.endswith(".odt"):
        text, note = _extract_odt(data, max_chars)
        return text, "ok" if text else "empty", note

    return "", "unsupported", "Unsupported attachment type for automatic text extraction"


@app.post("/attachments/extract")
async def extract_attachment(req: AttachmentExtractRequest, _: bool = Depends(verify_token)):
    try:
        data = base64.b64decode(req.data_base64, validate=True)
    except Exception as e:
        raise HTTPException(400, f"Invalid base64 attachment data: {e}")

    text, status, note = extract_attachment_text(
        req.filename,
        req.content_type,
        data,
        max(1000, min(req.max_chars or 20000, 50000)),
    )
    return {
        "filename": req.filename,
        "status": status,
        "note": note,
        "chars": len(text),
        "text": text,
    }

# ── Routes ─────────────────────────────────────────────────────────────────
@app.get("/")
async def root():
    return {"status": "ok", "mode": "distant" if IS_REMOTE else "local"}


@app.get("/health")
async def health(_: bool = Depends(verify_token)):
    try:
        models = await _available_models()
        if models and CONFIG["ollama_model"] not in models:
            CONFIG["ollama_model"] = models[0]
        return {
            "status": "ok", "ollama": True, "models": models,
            "current_model": CONFIG["ollama_model"],
            "ollama_url": CONFIG["ollama_url"],   # toujours visible, même en succès
            "mode": "distant" if IS_REMOTE else "local",
        }
    except Exception as e:
        return {"status": "degraded", "ollama": False, "error": str(e),
                "ollama_url": CONFIG["ollama_url"],   # visible aussi en cas d'échec —
                                                        # permet de voir QUELLE url a échoué
                "mode": "distant" if IS_REMOTE else "local"}



@app.post("/ssh/connect")
async def ssh_connect(cfg: SshConfig, _: bool = Depends(verify_token)):
    """Ouvre un tunnel SSH local vers Ollama distant.
    L'extension Thunderbird ne peut pas lancer SSH directement ; le backend Python le fait.
    """
    global SSH_PROC, SSH_CONFIG
    SSH_CONFIG.update(cfg.dict())

    # Si le port local répond déjà, on l'utilise tel quel. Cela permet aussi un tunnel lancé manuellement.
    if _port_open("127.0.0.1", SSH_CONFIG["local_port"]):
        CONFIG["ollama_url"] = _tunnel_url()
        return {"status": "ok", "already_open": True, "ollama_url": CONFIG["ollama_url"]}

    if SSH_PROC and SSH_PROC.poll() is None:
        SSH_PROC.terminate()
        try:
            SSH_PROC.wait(timeout=2)
        except subprocess.TimeoutExpired:
            SSH_PROC.kill()

    dest = f"{SSH_CONFIG['user']}@{SSH_CONFIG['host']}"
    forward = f"127.0.0.1:{SSH_CONFIG['local_port']}:{SSH_CONFIG['remote_ollama_host']}:{SSH_CONFIG['remote_ollama_port']}"
    cmd = [
        "ssh", "-N", "-L", forward,
        "-p", str(SSH_CONFIG["port"]),
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=30",
        dest,
    ]
    try:
        SSH_PROC = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except FileNotFoundError:
        raise HTTPException(500, "Commande ssh introuvable sur cette machine")

    deadline = time.time() + 8
    while time.time() < deadline:
        if SSH_PROC.poll() is not None:
            err = SSH_PROC.stderr.read() if SSH_PROC.stderr else ""
            raise HTTPException(502, f"Tunnel SSH arrêté immédiatement: {err.strip()}")
        if _port_open("127.0.0.1", SSH_CONFIG["local_port"]):
            CONFIG["ollama_url"] = _tunnel_url()
            return {"status": "ok", "ollama_url": CONFIG["ollama_url"]}
        await asyncio.sleep(0.2)

    raise HTTPException(504, "Tunnel SSH non joignable après ouverture. Vérifier clé SSH, host, port et accès serveur.")


@app.post("/ssh/disconnect")
async def ssh_disconnect(_: bool = Depends(verify_token)):
    global SSH_PROC
    if SSH_PROC and SSH_PROC.poll() is None:
        SSH_PROC.terminate()
        try:
            SSH_PROC.wait(timeout=2)
        except subprocess.TimeoutExpired:
            SSH_PROC.kill()
    SSH_PROC = None
    return {"status": "closed"}


@app.get("/ssh/status")
async def ssh_status(_: bool = Depends(verify_token)):
    running = bool(SSH_PROC and SSH_PROC.poll() is None) or _port_open("127.0.0.1", SSH_CONFIG["local_port"] )
    return {"running": running, "config": SSH_CONFIG, "ollama_url": _tunnel_url() if running else CONFIG["ollama_url"]}


@app.post("/config")
async def set_config(cfg: OllamaConfig, _: bool = Depends(verify_token)):
    CONFIG["ollama_url"]   = cfg.url
    if cfg.model:
        CONFIG["ollama_model"] = cfg.model
    CONFIG["temperature"]  = cfg.temperature
    # Valide immédiatement la config pour éviter un HTTP 500 plus tard dans /chat.
    await ensure_valid_model()
    return {"status": "ok", "ollama_url": CONFIG["ollama_url"], "current_model": CONFIG["ollama_model"]}


@app.get("/models")
async def list_models(_: bool = Depends(verify_token)):
    models = await _available_models()
    if models and CONFIG["ollama_model"] not in models:
        CONFIG["ollama_model"] = models[0]
    return {"models": models, "current_model": CONFIG["ollama_model"]}


@app.post("/chat")
async def chat(req: ChatRequest, _: bool = Depends(verify_token)):
    """Discussion sur LE mail actuellement ouvert. Si on change de mail,
    la conversation précédente est automatiquement oubliée."""
    global CURRENT_CONVERSATION, CURRENT_MAIL_ID

    if CURRENT_MAIL_ID != req.mail.message_id:
        CURRENT_CONVERSATION = []
        CURRENT_MAIL_ID = req.mail.message_id

    CURRENT_CONVERSATION.append({"role": "user", "content": req.user_message})
    messages = [{"role": "system", "content": build_system_prompt(req.mail)}] + CURRENT_CONVERSATION
    try:
        response = await ollama_chat(messages)
    except Exception:
        # Ne pas conserver dans l'historique une demande qui a échoué.
        CURRENT_CONVERSATION.pop()
        raise
    CURRENT_CONVERSATION.append({"role": "assistant", "content": response})

    return {"response": response, "nb_exchanges": len(CURRENT_CONVERSATION) // 2,
            "model": CONFIG["ollama_model"], "ollama_url": CONFIG["ollama_url"]}


@app.delete("/chat")
async def clear_chat(_: bool = Depends(verify_token)):
    global CURRENT_CONVERSATION, CURRENT_MAIL_ID
    CURRENT_CONVERSATION = []
    CURRENT_MAIL_ID = None
    return {"status": "cleared"}
