# Cyber Mfukoni — Automated SEO Blog Pipeline

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Built with OpenAI Agents SDK](https://img.shields.io/badge/agents-OpenAI%20Agents%20SDK-black.svg)](https://github.com/openai/openai-agents-python)

A multi-agent content pipeline that researches, writes, illustrates, audits, and
emails a publication-ready SEO blog article — end to end — for
[cybermfukoni.co.ke](https://www.cybermfukoni.co.ke), a Nairobi-based service that
helps Kenyans navigate government digital portals (eCitizen, KRA, NTSA, HELB,
GHRIS, SHA, TSC, BRS, and more).

It is built on the [OpenAI Agents SDK](https://github.com/openai/openai-agents-python),
with all chat/reasoning models routed through [OpenRouter](https://openrouter.ai)
(default: `anthropic/claude-3.5-sonnet`).

---

## How it works

A topic flows through a chain of specialist agents, each with a narrow job and a
hard handoff to the next:

```
  Content Strategist ──▶ Topic Guardrail ──▶ Workflow Coordinator
   (picks a topic)        (safety/relevance)      (entry point)
                                                       │
                                                       ▼
              Writer  ───────▶  Image Editor  ───────▶  SEO Auditor  ──▶  📧 email
        (researches + drafts)   (sources images)     (audits + saves)    (human review)
```

1. **Content Strategist** — if the queue is empty, crawls the site, searches for
   trending Kenyan government-portal issues, scores candidate topics, and proposes
   one keyword-optimised H1 title.
2. **Topic Guardrail** — approves/rejects on relevance, safety, and commercial viability.
3. **Workflow Coordinator** — validates the topic and hands a detailed brief to the Writer.
4. **Writer** — researches via web search, verifies URLs, and drafts a ~2,000-word
   Markdown tutorial with image placeholders.
5. **Image Editor** — replaces each placeholder with an Unsplash or DALL·E 3 image.
6. **SEO Auditor** — checks keywords, meta description, links (live-verifies every URL),
   structure, and readability, then emails the final draft for human approval.

A small Excel file (`content_plan.xlsx`) acts as the topic queue and tracks each
topic's status (`Pending` / `Done` / `Rejected` / `Error`).

---

## Tools the agents can call

| Tool | Purpose |
|------|---------|
| `crawl_website` | Returns the Cyber Mfukoni service catalogue + the confirmed internal-link registry. |
| `search_external_sources` | Live web search (Tavily) for fact verification. |
| `verify_url_is_live` | Checks every link returns 200 / follows redirects / flags broken URLs. |
| `read_sample_blog_style` | The editorial style guide (voice, structure, image placement, SEO rules). |
| `fetch_or_generate_image` | Sources an image via Unsplash or generates one with DALL·E 3. |
| `save_blog_draft` | Runs final pre-save checks and emails the approved draft. |

---

## Setup

```bash
# 1. Clone and enter the project
git clone https://github.com/<your-username>/cybermfukoni-blog-pipeline.git
cd cybermfukoni-blog-pipeline

# 2. Create a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure credentials
cp .env.example .env
# then edit .env with your real keys
```

### Loading the `.env` file

The script auto-loads a local `.env` on startup via
[`python-dotenv`](https://pypi.org/project/python-dotenv/) (included in
`requirements.txt`), so once you've copied `.env.example` to `.env` and filled
it in, no manual `export` is needed. Prefer real shell env vars? Those take
precedence over `.env`.

---

## Usage

Before running the full agent workflow, validate your local configuration:

```bash
python blog_pipeline.py --check-config
```

You can also inspect the spreadsheet queue without running agents:

```bash
python blog_pipeline.py --list-queue
```

Add a one-off topic to the queue and run it:

```bash
python blog_pipeline.py --topic "How to reset a GHRIS password in Kenya"
```

```bash
python blog_pipeline.py
```

- If `content_plan.xlsx` has a pending topic, the pipeline processes it.
- If the queue is empty, the **Content Strategist** generates a fresh trending topic first.
- On success, the finished draft is emailed to `RECEIVER_EMAIL` for human review,
  and the topic is marked `Done`.

To queue topics manually, add rows to `content_plan.xlsx` with columns
`Topic` and `Status` (set `Status` to `Pending`, or leave it blank). Rows marked
`Done`, `Rejected`, or `Error` are skipped so failed/rejected topics are not
retried forever unless you manually set them back to `Pending`.

---

## Required credentials

| Variable | What it's for | Where to get it |
|----------|---------------|-----------------|
| `OPENROUTER_API_KEY` | All chat/agent models | https://openrouter.ai/keys |
| `OPENAI_IMAGE_KEY` | DALL·E 3 image generation | https://platform.openai.com/api-keys |
| `TAVILY_API_KEY` | Live web search | https://app.tavily.com |
| `UNSPLASH_ACCESS_KEY` | *(optional)* real stock photos; blank = keyless placeholder | https://unsplash.com/developers |
| `SENDER_EMAIL` / `EMAIL_APP_PASSWORD` / `RECEIVER_EMAIL` | Emailing drafts via Gmail SMTP | Gmail [App Password](https://support.google.com/accounts/answer/185833) |

See [`.env.example`](.env.example) for the full list.

---

## Known limitations

- **`crawl_website` is a stub.** It returns a hard-coded catalogue, not a live
  scrape. Replace it with a real scraper (e.g. `httpx` + `BeautifulSoup`) for
  production use.
- **Images.** Real stock photos use the official [Unsplash API](https://unsplash.com/developers)
  when `UNSPLASH_ACCESS_KEY` is set; otherwise a keyless placeholder
  (picsum.photos) is used so the pipeline always yields a valid image URL.
  DALL·E 3 handles AI-generated illustrations when an OpenAI key is present.
- **Human-in-the-loop by design.** Drafts are emailed, not auto-published — a
  human approves before anything goes live.
- **Costs money to run.** OpenRouter, OpenAI (DALL·E), and Tavily are paid APIs.
  Dependency versions in `requirements.txt` are minimums and have not been
  exhaustively pinned/tested together.

---

## Disclaimer

Cyber Mfukoni is an independent private consultancy and is not affiliated with,
endorsed by, or part of the Government of Kenya or any state agency. This tool
generates **draft** content for human review; always verify facts, fees, and
official URLs before publishing.

---

## License

[MIT](LICENSE) © 2026 Julius Kipketer Leley
