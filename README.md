# Agent Mail IA for Thunderbird

<div align="center">

# 📧 Agent Mail IA for Thunderbird

**AI-powered email assistance for Thunderbird using local or remote Ollama models**

Generate professional email replies, analyze attachments, preserve Thunderbird signatures and conversation threads, and keep full control of your data.

![Thunderbird](https://img.shields.io/badge/Thunderbird-Compatible-blue)
![Ollama](https://img.shields.io/badge/Ollama-Supported-green)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![License](https://img.shields.io/badge/License-Experimental-orange)

</div>

---

## ✨ Features

### AI Email Assistant

- Generate professional email drafts
- Rewrite, shorten, expand, or translate replies
- Follow custom instructions and tone preferences
- Maintain context during iterative refinement

### Thunderbird Integration

- Works directly inside Thunderbird
- Opens a native Thunderbird reply window
- Preserves conversation history
- Preserves account identity
- Preserves SMTP configuration
- Preserves Thunderbird signatures

### Ollama Integration

- Local Ollama support
- Remote Ollama support via SSH tunnel
- Automatic model discovery
- Automatic fallback to valid models
- Health monitoring and diagnostics

### Attachment Processing

Supported attachment formats:

| Format | Support |
|----------|----------|
| TXT | ✅ |
| Markdown | ✅ |
| PDF | ✅ |
| DOCX | ✅ |
| XLSX | ✅ |
| PPTX | ✅ |
| ODT | ✅ |
| CSV | ✅ |
| JSON | ✅ |
| HTML | ✅ |
| PNG/JPG | ⚠️ OCR planned |
| Scanned PDF | ⚠️ OCR planned |

The extension automatically extracts text from supported attachments and provides it to the AI model when relevant.

---

## 🏗 Architecture

```text
┌─────────────────────┐
│ Thunderbird         │
│ WebExtension        │
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│ FastAPI Backend     │
│ localhost:7860      │
└──────────┬──────────┘
           │
     ┌─────┴─────┐
     │           │
     ▼           ▼
Local Ollama   SSH Tunnel
                  │
                  ▼
           Remote Ollama
```

---

## 🔄 Reply Workflow

```text
Open Email
    ↓
Read Message
    ↓
Extract Attachments
    ↓
Generate Draft with Ollama
    ↓
Open Native Thunderbird Reply
    ↓
Keep Signature
    ↓
Keep Conversation Thread
    ↓
Insert AI Draft
    ↓
User Review
    ↓
Send
```

---

## 🚀 Installation

### 1. Install Ollama

Download:

https://ollama.com

Example models:

```bash
ollama pull qwen3:8b
ollama pull llama3.3:70b
ollama pull mistral-small
```

---

### 2. Install Backend Dependencies

```bash
python -m venv venv
source venv/bin/activate

pip install \
  fastapi \
  uvicorn \
  httpx \
  pydantic \
  pypdf \
  python-docx \
  openpyxl \
  python-pptx
```

---

### 3. Start Backend

```bash
uvicorn backend_server_v40:app \
    --host 127.0.0.1 \
    --port 7860
```

Health check:

```bash
curl http://127.0.0.1:7860/health
```

---

### 4. Install Thunderbird Extension

1. Open Thunderbird
2. Extensions and Themes
3. Install Add-on From File
4. Select:

```text
agent-mail-ia-ssh-v40-attachments.xpi
```

5. Restart Thunderbird

---

## ⚙ Configuration

### Local Mode

```text
Backend URL:
http://127.0.0.1:7860
```

The backend communicates directly with Ollama.

### Remote SSH Mode

Configure:

```text
Host
Port
Username
```

Example:

```text
Host: myserver.example.com
Port: 22
User: anne-laure
```

The backend automatically creates a secure SSH tunnel to Ollama.

---

## 📎 Attachment Awareness

The extension displays which attachments were successfully extracted.

Example:

```text
📎 Attachments detected

✓ proposal.pdf (4,382 chars)
✓ pricing.xlsx (1,204 chars)
⚠ scan.png (OCR not available)
```

Users may explicitly instruct the AI:

> Please answer using the information contained in the attached proposal.

The extracted content will be included in the prompt sent to Ollama.

---

## 🔌 Backend API

### Health

```http
GET /health
```

### Available Models

```http
GET /models
```

### Configuration

```http
POST /config
```

### Chat

```http
POST /chat
```

### Clear Conversation

```http
DELETE /chat
```

---

## 🔒 Privacy & Security

Agent Mail IA is designed for privacy-first deployments.

### No Cloud Dependency

Your emails are not sent to:

- OpenAI
- Anthropic
- Google
- Microsoft
- Any third-party API

### Local Processing

All processing happens:

- On your machine
- Or on your trusted SSH server

### Secure Remote Access

Remote deployments use SSH tunneling instead of exposing Ollama publicly.

---

## 🩺 Troubleshooting

### HTTP 500 During Draft Generation

Possible causes:

- Invalid model
- Ollama not running
- Backend configuration issue
- Attachment extraction failure

Check backend logs.

---

### Localhost Is Unreachable

Verify backend status:

```bash
curl http://127.0.0.1:7860/health
```

---

### No Models Displayed

Verify:

```bash
ollama list
```

and:

```bash
curl http://127.0.0.1:11434/api/tags
```

---

### SSH Connected But No Generation

Check:

- SSH tunnel
- Remote Ollama service
- Firewall configuration

---

### Signature Appears But Draft Is Missing

This usually indicates a compose-body insertion issue.

Verify:

- Thunderbird version
- HTML/plain text compose mode
- Extension version

---

### Attachments Not Used

Verify that extraction succeeded and the attachment appears in the diagnostic section.

---

### Window Too Small

Use the latest extension version with the improved layout.

---

## 🛣 Roadmap

### Version 4.1

- OCR support (Tesseract)
- PNG/JPG text extraction
- Scanned PDF support
- Better attachment diagnostics

### Version 4.2

- Persistent conversation history
- Multi-email context
- Thread summarization

### Version 5.0

- Vision-language models
- Qwen-VL support
- Llama Vision support
- Native image understanding

---

## 👨‍💻 Developer Notes

### Backend

- FastAPI
- HTTPX
- Ollama API

### Thunderbird

- WebExtension APIs
- Native compose integration
- Reply workflow preservation

### Supported Platforms

- Linux
- Windows
- macOS

---

## 📄 License

Experimental open-source project.

Use at your own risk.

Contributions and improvements are welcome.
