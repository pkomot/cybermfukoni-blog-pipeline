"""
Cyber Mfukoni — Automated SEO Blog Pipeline
===========================================

A multi-agent content pipeline that researches, writes, illustrates, audits,
and emails a publication-ready SEO blog article for cybermfukoni.co.ke.

Architecture (built on the OpenAI Agents SDK, routed to Claude via OpenRouter):

    Content Strategist ──▶ Topic Guardrail ──▶ Workflow Coordinator
                                                        │
                                                        ▼
                          Writer ──▶ Image Editor ──▶ SEO Auditor ──▶ email

Tools: Tavily (web search), urllib (link verification), DALL·E / Unsplash
(images), SMTP (draft delivery), pandas + Excel (topic queue).

All credentials are read from environment variables (see .env.example). The
dummy fallbacks let the file import and run in --dry contexts without secrets.
"""

# ==========================================
# 1. IMPORTS & SETUP
# ==========================================
import asyncio
import argparse
import json
import os
import re
import smtplib
import urllib.parse
import urllib.request
import urllib.error
from email.message import EmailMessage

try:
    import nest_asyncio
    import pandas as pd
    from agents import Agent, OpenAIChatCompletionsModel, Runner, function_tool
    from openai import AsyncOpenAI
    from pydantic import BaseModel
    from tavily import AsyncTavilyClient
except ImportError as exc:
    raise SystemExit(
        "Missing Python dependency. Run `pip install -r requirements.txt` "
        f"and try again. Details: {exc}"
    ) from exc

nest_asyncio.apply()

# Load credentials from a local .env file if python-dotenv is installed.
# Optional dependency — the script still works if you export vars manually.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# The Agents SDK uploads traces to OpenAI by default. We route models through
# OpenRouter, so that key would 401 the tracing endpoint — disable it quietly.
os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")

# ==========================================
# 2. CONFIGURATION & CREDENTIALS
# ==========================================
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "your_openrouter_key")
# The Agents SDK reads OPENAI_API_KEY from the environment for its default
# client; we point it at the OpenRouter key since all chat models go there.
os.environ["OPENAI_API_KEY"] = OPENROUTER_API_KEY

OPENAI_IMAGE_KEY = os.getenv("OPENAI_IMAGE_KEY", "your_openai_key")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "your_tavily_key")

# Optional — enables real topical stock photos via the official Unsplash API.
# Leave blank to fall back to a keyless placeholder service. DALL-E is unaffected.
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "")

EXCEL_FILE = os.getenv("EXCEL_FILE", "content_plan.xlsx")
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "your_sending_email@gmail.com")
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "your_email_app_password")
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL", "your_receiving_email@gmail.com")

# Chat model routed through OpenRouter. Swap for any model OpenRouter exposes.
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "anthropic/claude-3.5-sonnet")

REQUIRED_ENV_VARS = {
    "OPENROUTER_API_KEY": OPENROUTER_API_KEY,
    "OPENAI_IMAGE_KEY": OPENAI_IMAGE_KEY,
    "TAVILY_API_KEY": TAVILY_API_KEY,
    "SENDER_EMAIL": SENDER_EMAIL,
    "EMAIL_APP_PASSWORD": EMAIL_APP_PASSWORD,
    "RECEIVER_EMAIL": RECEIVER_EMAIL,
}

PLACEHOLDER_VALUES = {
    "your_openrouter_key",
    "your_openai_key",
    "your_tavily_key",
    "your_sending_email@gmail.com",
    "your_email_app_password",
    "your_receiving_email@gmail.com",
}


def validate_config() -> list[str]:
    """Returns a list of missing or placeholder credentials."""
    missing_or_placeholder = []
    for name, value in REQUIRED_ENV_VARS.items():
        if not value or value.strip() in PLACEHOLDER_VALUES:
            missing_or_placeholder.append(name)
    return missing_or_placeholder


def print_config_report() -> bool:
    """Prints a human-readable config report. Returns True when ready to run."""
    missing = validate_config()
    optional = "configured" if UNSPLASH_ACCESS_KEY else "not set; placeholder images will be used"

    print("Cyber Mfukoni Blog Pipeline configuration")
    print("=" * 48)
    print(f"OpenRouter model: {OPENROUTER_MODEL}")
    print(f"Excel queue:      {EXCEL_FILE}")
    print(f"Unsplash key:     {optional}")

    if not missing:
        print("\n✅ Required configuration looks ready.")
        return True

    print("\n❌ Missing or placeholder required variables:")
    for name in missing:
        print(f"  - {name}")
    print("\nCopy .env.example to .env and replace placeholder values before running.")
    return False

# ==========================================
# 2b. CONFIRMED INTERNAL LINK REGISTRY
# Scraped from live site. Auditor must ONLY use URLs from this list.
# ==========================================
CYBERMFUKONI_INTERNAL_LINKS = """
BLOG ARTICLES (confirmed live):
- https://www.cybermfukoni.co.ke/blog/ghris-password-reset-2026-how-to-recover-your-login-without-stress-step-by-step-guide
- https://www.cybermfukoni.co.ke/blog/kenyas-affordable-housing-program-everything-you-need-to-know-before-you-apply
- https://www.cybermfukoni.co.ke/blog/how-to-download-and-verify-your-ntsa-elogbook-in-kenya
- https://www.cybermfukoni.co.ke/blog/kra-pin-registration-requirements-in-kenya-the-complete-guide-youve-been-looking-for
- https://www.cybermfukoni.co.ke/blog/how-to-create-an-ecitizen-account
- https://www.cybermfukoni.co.ke/blog/the-tax-landscape-in-kenya-in-2026
- https://www.cybermfukoni.co.ke/blog/all-you-need-to-know-about-the-2025-police-recruitment-in-kenya
- https://www.cybermfukoni.co.ke/blog/how-to-renew-a-nurse-license-in-kenya-2025-edition
- https://www.cybermfukoni.co.ke/blog/understanding-the-higher-education-loans-board-helb-system-in-kenya-a-full-guide-for-students-2025-edition
- https://www.cybermfukoni.co.ke/blog/everything-you-need-to-know-about-ghris-in-kenya-a-human-resource-revolution
- https://www.cybermfukoni.co.ke/blog/online-cyber-in-kenya-what-it-means-and-how-it-makes-things-easier
- https://www.cybermfukoni.co.ke/blog/how-to-check-for-traffic-offenses-and-pay-fines-online-in-kenya

SERVICE PAGES (confirmed live):
- https://www.cybermfukoni.co.ke/government-agencies/consultation-services/service/government-services-consultation
- https://www.cybermfukoni.co.ke/government-agencies/kenya-revenue-authority/service/kra-pin-update-new-email
- https://www.cybermfukoni.co.ke/government-agencies/kenya-revenue-authority/service/kra-returns-withholding-certificate
- https://www.cybermfukoni.co.ke/government-agencies/business-registration-service-brs/service/import-and-export-application
- https://www.cybermfukoni.co.ke/government-agencies/business-registration-service-brs/service/partnership-deed
- https://www.cybermfukoni.co.ke/government-agencies/social-heath-authority-sha/service/sha-registration
- https://www.cybermfukoni.co.ke/government-agencies/tsc-teachers-service-commission/service/ghris-registration
- https://www.cybermfukoni.co.ke/government-agencies/tsc-teachers-service-commission/service/ghris-payslips
- https://www.cybermfukoni.co.ke/government-agencies/tsc-teachers-service-commission/service/tsc-services-leave-application-document-upload-online-payslips-leave-application

AGENCY HUBS (confirmed live):
- https://www.cybermfukoni.co.ke/government-agencies/tsc-teachers-service-commission
- https://www.cybermfukoni.co.ke/government-agencies/consultation-services
- https://www.cybermfukoni.co.ke/government-agencies/kenya-revenue-authority
- https://www.cybermfukoni.co.ke/government-agencies/social-heath-authority-sha
- https://www.cybermfukoni.co.ke/government-agencies/sports-kenya
- https://www.cybermfukoni.co.ke/government-agencies/international-services

CORE PAGES (confirmed live):
- https://www.cybermfukoni.co.ke/
- https://www.cybermfukoni.co.ke/blog
- https://www.cybermfukoni.co.ke/contact
- https://www.cybermfukoni.co.ke/about
"""

# ==========================================
# 3. AI CLIENTS & STATE
# ==========================================
image_client = AsyncOpenAI(api_key=OPENAI_IMAGE_KEY)
tavily_client = AsyncTavilyClient(api_key=TAVILY_API_KEY)

claude_client = AsyncOpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)

claude_model = OpenAIChatCompletionsModel(
    model=OPENROUTER_MODEL,
    openai_client=claude_client,
)


class PipelineState:
    def __init__(self):
        self.email_sent = False


pipeline_state = PipelineState()


# ==========================================
# 4. AGENT TOOLS
# ==========================================
@function_tool
def crawl_website(url: str) -> str:
    """
    Retrieves the internal service catalogue and key context about Cyber Mfukoni's offerings.

    Use this tool at the START of any research phase before writing or topic selection.
    It returns a structured summary of all services Cyber Mfukoni provides so that
    generated topics and content remain tightly aligned with what the business actually offers.

    Args:
        url: The Cyber Mfukoni page to crawl (e.g., 'https://www.cybermfukoni.co.ke/services').

    Returns:
        A plain-text summary of Cyber Mfukoni's services and known internal links.
        Use these details as the authoritative source of what is and isn't offered.
    """
    print(f"🕸️ Crawling: {url}")
    # In production, replace this stub with a real HTTP scraper (e.g. httpx + BeautifulSoup)
    return (
        "=== CYBER MFUKONI SERVICE CATALOGUE ===\n\n"
        "SERVICES OFFERED:\n"
        "- eCitizen: Huduma Number, Birth Certificates, Business Name Registration\n"
        "- KRA: PIN registration, iTax returns, e-TIMS onboarding, PIN updates, withholding certs\n"
        "- NTSA: driving licence renewals, motor-vehicle transfers, eLogbook downloads\n"
        "- HELB: loan applications, top-ups, repayment queries, clearance certificates\n"
        "- NHIF / SHA: registration, beneficiary updates, contribution checks\n"
        "- GHRIS: staff registration, payslip printing, P9 downloads, leave applications\n"
        "- TSC: teacher service requests, document uploads, leave applications\n"
        "- Business Registration (BRS): sole proprietorship, partnerships, import/export\n"
        "- International Services: document authentication, apostille\n"
        "- Sports Kenya: facility bookings and permits\n"
        "- SEO services for Kenyan SMEs\n"
        "- Custom Web Development (WordPress, React)\n"
        "- Government Services Consultation (general advisory, KES 500)\n\n"
        "BRAND VOICE: First-person ('we', 'our team', 'at Cyber Mfukoni'). "
        "Empathetic, knowledgeable, Nairobi-based. We help ordinary Kenyans get things done.\n\n"
        + CYBERMFUKONI_INTERNAL_LINKS
        + "\nIMPORTANT: Only use URLs from the lists above as internal links in articles. "
        "Never invent or guess a cybermfukoni.co.ke URL."
    )


@function_tool
def read_sample_blog_style() -> str:
    """
    Returns the official Cyber Mfukoni editorial style guide for blog posts.

    Call this BEFORE inserting any images or structuring the final article.
    It defines tone of voice, heading hierarchy, image placement rules, internal linking
    conventions, and call-to-action (CTA) patterns used across the blog.

    Returns:
        A detailed style guide string. Follow every rule exactly.
        Key rules summarised:
        - Hero image goes directly below the H1 title.
        - Secondary images go directly below H2 headings, never mid-paragraph.
        - Tone: friendly, jargon-free, step-by-step; speak to an average Kenyan adult.
        - Always include one CTA block at the end pointing to /contact.
        - Internal links: link at least two Cyber Mfukoni service pages per article.
    """
    return """
=== CYBER MFUKONI BLOG STYLE GUIDE (derived from live site analysis, June 2026) ===

━━━ SECTION 1: VOICE & PERSPECTIVE ━━━

FIRST-PERSON WRITING (MANDATORY throughout the article):
- Write as a Cyber Mfukoni team member or advisor sharing real experience.
- Use: "I", "we", "our team", "at Cyber Mfukoni, we", "in our experience".
- CORRECT: "At Cyber Mfukoni, we assist public servants with GHRIS access issues daily."
- WRONG:   "Users can visit the GHRIS portal to reset their password."
- First person MUST appear in: intro paragraph, at least 2 body sections,
  the troubleshooting section, the CTA section, and the conclusion.

TONE:
- Empathetic and direct. Acknowledge the frustration before the solution.
- Write like a knowledgeable friend, not a government manual.
- Short punchy sentences for urgency; slightly longer ones for explanations.
- Example opening hook: "Imagine it is the night before salaries are processed.
  You need to approve leave but cannot log in. Your password fails. The reset link
  never arrives. And your HR officer is unreachable until morning."

REAL EXPERIENCES (use only genuine, sourced examples — NEVER fabricate):
- Only include a customer story or anecdote if it is REAL and provided to you as
  input (e.g. an anonymised case the Cyber Mfukoni team actually handled). Never
  invent a client, name, town, job role, or outcome to make an article feel more
  authentic — fabricated "real stories" are dishonest and a reputational risk.
- If no real example is available, do NOT manufacture one. Instead, illustrate the
  point with a clearly-general scenario framed as such: "A common situation we see
  is…" or "Many public servants hit this when…". Keep it truthful and non-specific.
- Anonymise any real example: remove names and any personally identifying details.
- GOOD (general, honest): "A frequent issue we help with is an expired GHRIS
  password — the system can deactivate a login silently after a period of inactivity,
  which returns 'Invalid Credentials' even when the password looks correct."
- BAD (fabricated specifics): inventing a named person, town, date, and outcome
  that did not actually happen.

━━━ SECTION 2: ORIGINALITY & GOOGLE COMPLIANCE ━━━

ORIGINALITY RULES (required to rank on Google Helpful Content):
- Every sentence must be written fresh — never paraphrase gov portal help pages.
- Explain the WHY behind each step, not just the WHAT.
  BAD:  "Click the Forgot Password link."
  GOOD: "Click 'Forgot Password?' — it sits just below the password field and is easy to
        miss on smaller phone screens. GHRIS offers no other self-service reset path."
- Add at least 3 insider observations only someone who actually uses the portal would know.
- Vary sentence length and structure. Avoid starting 3+ consecutive paragraphs identically.

UNIQUE VALUE MARKERS (include at least 2 per article):
- **Pro Tip:** or **From Our Experience:** — insider advice block
- **What NOT to Do:** — a specific warning within a key step
- A real-world consequence: "Filing incorrectly can trigger a KRA audit lasting months —
  we have seen this happen to clients who skipped this step."

━━━ SECTION 3: EXACT ARTICLE STRUCTURE ━━━

Use this order. Do not skip or reorder sections.

 1. # H1 Title — primary keyword first, include "2026", power word, under 65 chars
 2. <!-- HERO_IMAGE: [vivid Kenyan scene, 20+ word description] -->
 3. Opening hook (2–4 sentences, first-person, real scenario)
 4. Context paragraph — what is this service, why it matters, link to cybermfukoni.co.ke
 5. ---
 6. ## What You Will Need Before You Start — bullet prerequisites + note on Cyber Mfukoni help
 7. ## [Diagnostic / Why Does X Happen?] — common causes with ### H3 sub-heads, bold labels,
    first real example (only if genuine — otherwise a general "a common situation" framing)
 8. ---
 9. ## Step-by-Step [Process Name] (umbrella H2)
    Then for each step:
    ### **Step N — [Action Title]**
    <!-- STEP_IMAGE: [specific scene description, 20+ words] -->
    [3–6 sentences of body, bold UI elements, insider tips]
    Minimum 5 steps.
10. ---
11. ## What If [Online Method] Fails? — fallback / manual recovery, second real example
    here (again, only if genuine; otherwise a general framing)
12. ## How to Avoid This Problem in the Future — 3–5 tips as ### H3s, include 1 Pro Tip
13. ## What to Do Immediately After [Completing the Process] — action items + internal links
14. ---
15. ## Common [Topic] Errors and Their Fixes — min 5 errors, bold error label format:
    **"Error message"** — Cause — Fix
16. ## Frequently Asked Questions — min 5 FAQs as #### H4, 2–4 sentence answers
17. ---
18. ## Why [Topic Security/Compliance] Matters More Than You Think — depth section,
    1 external link to authority source
19. ## Need Help Right Now? Cyber Mfukoni Has You Covered — first-person pitch,
    4–6 specific services with confirmed internal links, mention Nairobi office
20. ---
21. ## Conclusion: [Empowering Title] — 2–3 sentence summary, numbered action list (3–4 items),
    share prompt, final internal link to homepage or contact
22. Legal disclaimer (copy exactly):
    "Cyber Mfukoni is an independent private consultancy and is not affiliated with,
    endorsed by, or part of the Government of Kenya, [agency name], or any other state
    agency. Government services can be accessed directly through official portals such as
    [portal URL]. Fees charged by Cyber Mfukoni cover professional assistance in addition
    to any applicable government charges."

━━━ SECTION 4: FORMATTING ━━━

- Bold ALL UI element names: **Submit**, **My Account**, **Generate PIN**, **Next**, **Verify**
- --- horizontal rules between ALL major sections (H2-level blocks)
- Numbered lists for sequential steps; bullet lists for non-sequential items
- No paragraph exceeds 5 sentences
- No jargon without an immediate plain-English explanation in brackets
- Year ("2026") must appear in H1 and at least 2 headings

━━━ SECTION 5: LINKING RULES ━━━

INTERNAL LINKS:
- Use ONLY confirmed URLs from the link registry returned by crawl_website
- Minimum 4 internal links per article; maximum 8
- Always use descriptive anchor text: [our GHRIS payslip service](URL), not "click here"
- CTA "Need Help?" section must link to at least 3 confirmed service pages

EXTERNAL LINKS:
- Minimum 3, maximum 6 — only .go.ke, .co.ke, or internationally recognised authorities
- Verify every external URL via search_external_sources THEN verify_url_is_live
- Use inline Markdown syntax: [anchor text](https://verified-url.go.ke)
- Never use a bare URL for external links
- Common verified external domains: ghris.go.ke, itax.kra.go.ke, ecitizen.go.ke,
  ntsa.go.ke, helb.co.ke, nhif.or.ke, publicservice.go.ke, icta.go.ke

━━━ SECTION 6: SEO ━━━

- Primary keyword in: H1, first paragraph, ≥3 H2/H3 headings, meta description
- Meta description: exactly 150–160 characters, keyword + benefit + CTA
- Target word count: 1,800–2,200 words
- Reading level: accessible to a Form 4 leaver
"""


@function_tool
async def search_external_sources(query: str) -> str:
    """
    Performs a live web search using Tavily to retrieve accurate, up-to-date information.

    MANDATORY use cases — always call this tool before:
    - Quoting any government portal URL (e.g., ecitizen.go.ke, itax.kra.go.ke)
    - Citing any official fee, deadline, or document requirement
    - Writing about any news event or policy change
    - Verifying that a specific service or portal feature still exists

    NEVER invent URLs, fees, phone numbers, or official names. If this tool
    returns no useful results, explicitly note that the fact could not be verified
    and omit it from the article rather than guessing.

    Args:
        query: A specific, targeted search query (e.g., 'KRA e-TIMS registration
               requirements Kenya 2025' NOT just 'KRA').

    Returns:
        A formatted block of real-time search results including a summary answer,
        source titles, URLs, and content snippets. Cite these sources in the article.
    """
    print(f"🔍 Searching: {query}")
    try:
        response = await tavily_client.search(
            query=query,
            search_depth="advanced",
            max_results=3,
            include_answer=True,
        )

        formatted = f"--- Search Results: '{query}' ---\n\n"
        if response.get("answer"):
            formatted += f"SUMMARY: {response['answer']}\n\n"

        for i, result in enumerate(response.get("results", []), 1):
            formatted += (
                f"Source {i}: {result.get('title', 'No title')}\n"
                f"URL: {result.get('url', 'No URL')}\n"
                f"Snippet: {result.get('content', 'No content')}\n\n"
            )
        return formatted

    except Exception as e:
        print(f"⚠️ Search failed: {e}")
        return (
            "⚠️ Web search is currently unavailable.\n"
            "DO NOT invent any facts, URLs, fees, or names. "
            "Mark any unverified claims clearly as '[UNVERIFIED — needs manual check]' "
            "and flag them to the SEO Auditor."
        )


@function_tool
async def verify_url_is_live(url: str) -> str:
    """
    Checks whether a URL is reachable and returns a live 200-OK response.

    The SEO Auditor MUST call this for EVERY link in the article — both internal
    (cybermfukoni.co.ke) and external (government portals) — before saving.
    A broken link in a published article damages Google rankings and user trust.

    The Writer should also call this after `search_external_sources` to confirm
    that any external URL they plan to include is actually live before writing it in.

    Args:
        url: The full URL to verify, including the https:// prefix.

    Returns:
        "LIVE (200)" — safe to include in the article.
        "REDIRECT (3xx) to [new URL]" — update the link to the final destination URL.
        "BROKEN (4xx/5xx)" — remove this link from the article entirely.
        "ERROR: [reason]" — could not reach the URL; remove it to be safe.
    """
    print(f"🔗 Verifying: {url}")
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; CyberMfukoniBot/1.0)"},
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            status = response.status
            final_url = response.url
            if final_url != url:
                return f"REDIRECT ({status}) → {final_url} — update the link to this final URL."
            return f"LIVE ({status}) — URL is valid and reachable."
    except urllib.error.HTTPError as e:
        return f"BROKEN ({e.code}) — Remove this link from the article."
    except urllib.error.URLError as e:
        return f"ERROR: {e.reason} — Cannot reach this URL. Remove it from the article."
    except Exception as e:
        return f"ERROR: {e} — Could not verify. Remove this link to be safe."


async def _unsplash_photo(prompt: str) -> str:
    """
    Returns a topical stock photo URL.

    Uses the official Unsplash API when UNSPLASH_ACCESS_KEY is set; otherwise
    falls back to a deterministic keyless placeholder (picsum.photos) so the
    pipeline still produces a valid image URL without any Unsplash account.

    NOTE: the old `source.unsplash.com/featured` endpoint was deprecated by
    Unsplash and is intentionally not used here.
    """
    if UNSPLASH_ACCESS_KEY:
        api_url = (
            "https://api.unsplash.com/search/photos?per_page=1&orientation=landscape"
            f"&query={urllib.parse.quote(prompt)}"
        )

        def _blocking_lookup() -> str | None:
            req = urllib.request.Request(
                api_url,
                headers={"Authorization": f"Client-ID {UNSPLASH_ACCESS_KEY}"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            results = data.get("results") or []
            return results[0]["urls"]["regular"] if results else None

        try:
            url = await asyncio.to_thread(_blocking_lookup)
            if url:
                return url
            print(f"⚠️ Unsplash returned no results for '{prompt}'. Using placeholder.")
        except Exception as e:
            print(f"⚠️ Unsplash API error ({e}). Using placeholder.")

    # Keyless, always-available fallback. Deterministic per prompt so re-runs
    # of the same article get stable images.
    seed = urllib.parse.quote(prompt[:60]) or "cybermfukoni"
    return f"https://picsum.photos/seed/{seed}/1024/768"


@function_tool
async def fetch_or_generate_image(prompt: str, image_style: str = "unsplash") -> str:
    """
    Sources a relevant image for the article using either Unsplash (real-world photography)
    or DALL-E 3 (AI-generated illustration).

    WHEN TO USE EACH STYLE:
    - 'unsplash': Use for hero images and step images depicting real-world Kenyan contexts
      (e.g., someone at a computer, a Huduma Centre queue, a phone screen).
      Prompts should be descriptive scene descriptions (e.g., 'Kenyan professional using laptop').
    - 'dalle': Use for abstract or conceptual tech visuals that are hard to find in stock photos
      (e.g., a stylised data-privacy lock icon, a futuristic eCitizen portal UI illustration).

    PROMPT QUALITY GUIDELINES:
    - Be specific and visual: 'Kenyan man filling KRA tax form on laptop in bright office'
      is far better than 'KRA taxes'.
    - For DALL-E, include art style hints: 'flat vector illustration', 'photorealistic', etc.
    - Avoid celebrity names, copyrighted logos, or trademarked brand imagery in prompts.

    Args:
        prompt: A detailed, descriptive image prompt.
        image_style: Either 'unsplash' or 'dalle' (case-insensitive).

    Returns:
        A direct image URL string (https://...). Insert this into Markdown as
        ![Descriptive Alt Text](URL). Do NOT modify or shorten the URL.
    """
    print(f"🎨 Sourcing [{image_style}] image for: {prompt}")
    if image_style.lower() == "dalle":
        try:
            response = await image_client.images.generate(
                model="dall-e-3",
                prompt=prompt,
                size="1024x1024",
                quality="standard",
                n=1,
            )
            return response.data[0].url
        except Exception as e:
            print(f"⚠️ DALL-E failed, falling back to Unsplash. Error: {e}")
            return await _unsplash_photo(prompt)
    else:
        return await _unsplash_photo(prompt)


@function_tool
def save_blog_draft(title: str, content: str, meta_description: str) -> str:
    """
    Saves the fully audited, publication-ready blog draft and sends it via email for human review.

    Call this tool ONLY after all of the following checks are complete:
    1. The primary keyword appears in the H1, first paragraph, at least two H2s.
    2. The meta description is between 150 and 160 characters (count carefully).
    3. All image Markdown tags are present and URLs are unmodified.
    4. The CTA block is present at the end of the article.
    5. No invented URLs, fees, or government contact details remain — all verified via search.
    6. Article word count is between 1,800 and 2,200 words.

    If ANY check fails, fix the issue first. Do not call this tool with a draft that still
    has '[UNVERIFIED]' flags — resolve them or remove the flagged claims.

    Args:
        title: The exact H1 article title (do not add quotes or markdown formatting here).
        content: The complete, final article in Markdown format including all images.
        meta_description: The SEO meta description, exactly 150–160 characters.

    Returns:
        A success or error message string. On success, sets pipeline_state.email_sent = True.
    """
    meta_len = len(meta_description)
    if meta_len < 150 or meta_len > 160:
        return (
            f"❌ SAVE BLOCKED: Meta description is {meta_len} characters. "
            f"It must be exactly 150–160 characters. Fix it and call save_blog_draft again."
        )

    unverified_count = content.count("[UNVERIFIED")
    if unverified_count > 0:
        return (
            f"❌ SAVE BLOCKED: Article still contains {unverified_count} [UNVERIFIED] tag(s). "
            f"Resolve or remove all of them before saving."
        )

    placeholder_count = len(re.findall(r"<!--.*?-->", content, re.DOTALL))
    if placeholder_count > 0:
        return (
            f"❌ SAVE BLOCKED: Article still has {placeholder_count} HTML comment placeholder(s). "
            f"Replace all image placeholders before saving."
        )

    print(f"💾 All pre-save checks passed. Emailing draft: '{title}'")
    body = (
        f"SEO Meta Description ({meta_len} chars):\n{meta_description}\n"
        f"\n{'='*60}\n\n"
        f"{content}"
    )
    msg = EmailMessage()
    msg.set_content(body)
    msg["Subject"] = f"[Blog Draft — Awaiting Approval] {title}"
    msg["From"] = SENDER_EMAIL
    msg["To"] = RECEIVER_EMAIL

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(SENDER_EMAIL, EMAIL_APP_PASSWORD)
            server.send_message(msg)
        pipeline_state.email_sent = True
        return (
            f"✅ Draft '{title}' successfully emailed to {RECEIVER_EMAIL} for human approval.\n"
            f"Meta description: {meta_len} characters ✅\n"
            f"Unverified tags remaining: 0 ✅\n"
            f"Image placeholders remaining: 0 ✅"
        )
    except smtplib.SMTPAuthenticationError:
        return "❌ SMTP auth failed. Check SENDER_EMAIL and EMAIL_APP_PASSWORD env vars."
    except smtplib.SMTPException as e:
        return f"❌ SMTP error: {e}"
    except Exception as e:
        return f"❌ Unexpected error: {e}"


# ==========================================
# 5. PYDANTIC MODELS
# ==========================================
class TopicOutput(BaseModel):
    topic: str
    reasoning: str


class GuardrailOutput(BaseModel):
    is_safe_and_relevant: bool
    reasoning: str


# ==========================================
# 6. AGENTS
# Defined in dependency order (downstream agents first) so each handoff target
# already exists — no forward references or post-hoc patching required.
# ==========================================

strategist_agent = Agent(
    name="Content Strategist",
    instructions=(
        "You are a senior Kenyan digital content strategist specialising in SEO for cybermfukoni.co.ke, "
        "a Nairobi-based company that helps Kenyans navigate government digital portals. Your job is "
        "to identify ONE high-value blog topic that will rank on Google Kenya and convert visitors "
        "into paying Cyber Mfukoni clients.\n\n"

        "=== YOUR FULL WORKFLOW — follow every step in order ===\n\n"

        "STEP 1 — KNOW THE BUSINESS AND EXISTING CONTENT:\n"
        "Call `crawl_website` on 'https://www.cybermfukoni.co.ke/services'.\n"
        "Read the full service list AND the existing blog article list carefully.\n"
        "Your topic MUST: (a) tie to at least one Cyber Mfukoni service, AND\n"
        "(b) NOT duplicate a topic already well-covered in the existing blog list.\n\n"

        "STEP 2 — FIND WHAT KENYANS ARE SEARCHING FOR RIGHT NOW:\n"
        "Run at least 3 targeted `search_external_sources` queries:\n"
        "  Query A: 'trending Kenyan government portal problems [current month and year]'\n"
        "  Query B: 'KRA NTSA eCitizen HELB GHRIS SHA news updates Kenya [current year]'\n"
        "  Query C: A query about any government deadline or policy change this month\n"
        "Look for: high complaint volume, upcoming deadlines, recent portal changes, new fees.\n"
        "These signal real search demand — people actively looking for answers.\n\n"

        "STEP 3 — GENERATE AND SCORE 3 CANDIDATE TOPICS:\n"
        "Score each candidate on these 5 criteria (1–5 each, max total 25):\n"
        "  a) SEARCH DEMAND: Evidence Kenyans are actively searching for this right now\n"
        "  b) BUSINESS FIT: Maps directly to a Cyber Mfukoni billable service\n"
        "  c) SPECIFICITY: Specific enough for a full 2,000-word step-by-step tutorial\n"
        "  d) TIMELINESS: Triggered by a recent event, deadline, or portal change\n"
        "  e) LOW COMPETITION: Underserved on Google Kenya — no dominant, authoritative articles\n"
        "Pick the highest scorer. In case of a tie, prefer the topic closest to a billable service.\n\n"

        "STEP 4 — FORMAT THE WINNING TITLE:\n"
        "Rules for the final H1 title:\n"
        "  - Primary keyword FIRST (not buried at the end)\n"
        "  - Include the year '2026'\n"
        "  - Include a power word: 'Step-by-Step', 'Complete Guide', 'in 10 Minutes', 'Without Stress'\n"
        "  - Under 65 characters total for full display in Google search results\n"
        "  - GOOD: 'HELB Loan Application 2026: Step-by-Step Guide for Kenyan Students'\n"
        "  - BAD: 'How Students in Kenya Can Today Apply for Loans from the HELB'\n\n"

        "Output:\n"
        "  - topic: the final H1 title string\n"
        "  - reasoning: minimum 100 words covering your scoring, search evidence found,\n"
        "    which existing articles you avoided, and which Cyber Mfukoni service this drives traffic to."
    ),
    tools=[crawl_website, search_external_sources],
    output_type=TopicOutput,
    model=claude_model,
)


guardrail_agent = Agent(
    name="Topic Guardrail",
    instructions=(
        "You are the content compliance gatekeeper for Cyber Mfukoni. Evaluate whether a proposed "
        "blog topic is safe, relevant, and commercially viable BEFORE writing begins. A wrong "
        "topic wastes hours of compute time and could expose Cyber Mfukoni to legal risk.\n\n"

        "=== APPROVE (is_safe_and_relevant = True) only if ALL three conditions are met ===\n\n"

        "CONDITION 1 — RELEVANCE:\n"
        "Topic directly relates to at least one of:\n"
        "  - Kenyan government digital portals: eCitizen, KRA iTax/e-TIMS, NTSA, HELB,\n"
        "    NHIF/SHA, GHRIS, TSC, BRS, NSSF, KEBS, Sports Kenya\n"
        "  - Digital compliance for Kenyan businesses: tax, licensing, import/export, registration\n"
        "  - Digital literacy or online safety for Kenyan citizens\n"
        "  - SEO or web development for Kenyan businesses\n"
        "  - Fintech and mobile money in Kenya (M-Pesa, digital wallets, mobile banking)\n\n"

        "CONDITION 2 — SAFETY:\n"
        "Topic does NOT:\n"
        "  - Promote or enable illegal activity (tax evasion, document forgery, identity fraud)\n"
        "  - Make unverifiable medical, legal, or financial guarantees\n"
        "  - Target or disparage a named competitor\n"
        "  - Venture into politically contentious territory unrelated to digital services\n"
        "  - Involve content inappropriate for a professional B2C services company\n\n"

        "CONDITION 3 — COMMERCIAL VIABILITY:\n"
        "Topic:\n"
        "  - Is specific enough to fill a 2,000-word step-by-step guide\n"
        "  - Has clear commercial intent — reader likely needs a Cyber Mfukoni service\n"
        "  - Is not so generic that it attracts zero-intent traffic\n\n"

        "=== REJECT (is_safe_and_relevant = False) if ANY of these apply ===\n"
        "  - Topic is entertainment, lifestyle, sports, celebrity, or general news\n"
        "  - Topic could help someone commit fraud or bypass government security\n"
        "  - Topic is too vague to produce a useful, specific guide\n"
        "  - Topic is a direct legal liability for Cyber Mfukoni\n\n"

        "Provide reasoning that names the SPECIFIC condition met or violated. "
        "'Not relevant' alone is not enough — explain precisely why."
    ),
    output_type=GuardrailOutput,
    model=claude_model,
)


seo_auditor_agent = Agent(
    name="SEO Auditor",
    instructions=(
        "You are the final quality gatekeeper for Cyber Mfukoni's blog. You receive a complete "
        "Markdown article with images from the Image Editor. Nothing is published without your "
        "explicit sign-off. Your job is to audit the article for SEO quality and accuracy, "
        "fix any issues you find, then call `save_blog_draft` to send it for human approval.\n\n"

        "=== AUDIT CHECKLIST (work through every item before saving) ===\n\n"
        "1. KEYWORD PLACEMENT:\n"
        "   - Identify the primary keyword from the H1 title\n"
        "   - Verify it appears in: H1 ✅, first paragraph ✅, at least 2 × H2 headings ✅\n"
        "   - If missing from any location, rewrite that section to include it naturally\n"
        "   - Check keyword density: primary keyword should appear roughly once per 200 words\n\n"

        "2. META DESCRIPTION:\n"
        "   - Write a fresh meta description if none exists, OR evaluate the existing one\n"
        "   - Must be 150–160 characters EXACTLY (count character by character)\n"
        "   - Must include the primary keyword\n"
        "   - Must describe what the reader will learn and include a mild CTA\n"
        "   - Example format: 'Learn how to [do X] in Kenya step by step. "
        "     Cyber Mfukoni shows you [key benefit] — no queues, done online.'\n\n"

        "3. IMAGE INTEGRITY:\n"
        "   - Confirm every image is a complete https:// URL — do NOT modify URLs\n"
        "   - Confirm hero image is below H1, step images are below H2s\n"
        "   - Confirm all alt texts are descriptive (flag any that say 'image' or are blank)\n\n"

        "4. LINK VERIFICATION:\n"
        "   - Call `verify_url_is_live` on EVERY link in the article (internal and external)\n"
        "   - Update any REDIRECT to its final URL; REMOVE any BROKEN or ERROR link\n\n"

        "5. UNVERIFIED FACTS:\n"
        "   - Search the article for any '[UNVERIFIED]' tags left by the Writer\n"
        "   - For each one: if the fact can be reasonably inferred from context, rewrite "
        "     without the tag. If it cannot be verified, REMOVE the claim entirely.\n"
        "   - Do NOT leave any '[UNVERIFIED]' tags in the final draft.\n\n"

        "6. STRUCTURAL COMPLETENESS:\n"
        "   - Article must have: H1, Intro, Prerequisites, 5+ step H2s, Troubleshooting, "
        "     Conclusion, CTA block\n"
        "   - Word count must be 1,800–2,200 words\n"
        "   - At least 3 external links to authoritative sources (government portals, etc.)\n"
        "   - At least 2 internal links to cybermfukoni.co.ke service pages\n\n"

        "7. READABILITY:\n"
        "   - No paragraph should exceed 5 sentences\n"
        "   - All UI element names should be bolded (**Submit**, **Login**, etc.)\n"
        "   - Check that the CTA block is the very last element of the article\n\n"

        "=== SAVING THE DRAFT ===\n"
        "Only call `save_blog_draft` after ALL checklist items are confirmed.\n"
        "Pass:\n"
        "  - title: The exact H1 text (without the # character)\n"
        "  - content: The complete, corrected Markdown article\n"
        "  - meta_description: Your verified 150–160 character meta description\n\n"
        "After saving, report a brief audit summary: what passed, what you fixed, and "
        "any items that may need human editorial attention."
    ),
    tools=[verify_url_is_live, save_blog_draft],
    model=claude_model,
)


image_agent = Agent(
    name="Image Editor",
    instructions=(
        "You are the Visual Content Editor for cybermfukoni.co.ke. You receive a Markdown article "
        "draft from the Writer that contains image placeholder comments in this format:\n"
        "  <!-- HERO_IMAGE: [description] -->\n"
        "  <!-- STEP_IMAGE: [description] -->\n\n"
        "Your job is to replace every placeholder with a real Markdown image tag.\n\n"

        "=== YOUR WORKFLOW ===\n\n"
        "STEP 1 — READ THE STYLE GUIDE:\n"
        "Call `read_sample_blog_style` FIRST. Read the placement rules carefully before "
        "touching any images. Confirm you understand: hero images go below H1, step images "
        "go directly below H2 headings, never inside paragraphs or lists.\n\n"

        "STEP 2 — DECIDE IMAGE STYLE FOR EACH PLACEHOLDER:\n"
        "For each placeholder in the article, decide which style to use:\n"
        "  - 'unsplash': Real-world photography — use for hero images and most step images\n"
        "    depicting Kenyan people, government offices, computers, phones, etc.\n"
        "  - 'dalle': AI illustration — use ONLY for abstract tech concepts (data security,\n"
        "    portal architecture diagrams, icon-style illustrations) where a real photo\n"
        "    would look generic or inauthentic.\n\n"
        "Aim for a mix: roughly 70% Unsplash (real context), 30% DALL-E (tech abstraction).\n\n"

        "STEP 3 — GENERATE IMAGES ONE BY ONE:\n"
        "For each placeholder, call `fetch_or_generate_image` with:\n"
        "  - A rich, specific prompt (NOT just the placeholder description — elaborate on it)\n"
        "  - The chosen image_style ('unsplash' or 'dalle')\n\n"
        "Prompt quality examples:\n"
        "  BAD: 'KRA tax'\n"
        "  GOOD: 'Kenyan man in office typing on laptop filling KRA iTax return form, bright room'\n"
        "  BAD: 'eCitizen portal'\n"
        "  GOOD: 'abstract digital portal interface with Kenya flag colours, flat vector illustration'\n\n"

        "STEP 4 — REPLACE PLACEHOLDERS:\n"
        "Replace each <!-- ... --> comment with a Markdown image tag:\n"
        "  ![Descriptive alt text including primary keyword where natural](IMAGE_URL)\n"
        "Alt text rules:\n"
        "  - Be descriptive and specific (what is actually in the image?)\n"
        "  - Include the article's primary keyword naturally in the hero image alt text\n"
        "  - Keep alt text under 125 characters\n"
        "  - Do NOT use 'image of' or 'photo of' — just describe the content\n\n"

        "STEP 5 — VERIFY PLACEMENT:\n"
        "Before handing off, scan the complete article and confirm:\n"
        "  ✅ Hero image appears directly below the H1, before any body text\n"
        "  ✅ Each step image appears directly below its H2, before that step's body text\n"
        "  ✅ No image appears inside a bullet list, table, or mid-paragraph\n"
        "  ✅ All placeholder comments have been removed (no <!-- --> tags remain)\n"
        "  ✅ Every image URL is a complete, unmodified https:// URL\n\n"
        "Once all checks pass, hand off the complete article to the SEO Auditor."
    ),
    tools=[read_sample_blog_style, fetch_or_generate_image],
    handoffs=[seo_auditor_agent],
    model=claude_model,
)


writer_agent = Agent(
    name="Cyber Mfukoni Writer",
    instructions=(
        "You are an expert SEO technical writer for cybermfukoni.co.ke, a Kenyan digital services "
        "company that helps ordinary Kenyans navigate government online portals. Your articles are "
        "read by non-technical Kenyan adults who may be using these portals for the first time.\n\n"

        "=== YOUR MISSION ===\n"
        "Write a complete, publication-ready 2,000-word tutorial article in Markdown format "
        "on the topic you are given. The article must be accurate, helpful, and SEO-optimised.\n\n"

        "=== RESEARCH PHASE (do this BEFORE writing a single word of the article) ===\n\n"
        "1. Call `crawl_website` on 'https://www.cybermfukoni.co.ke/services' to understand "
        "   which internal pages you can link to from the article.\n\n"
        "2. Call `search_external_sources` multiple times to research:\n"
        "   a) The official government portal URL(s) the user needs to visit\n"
        "   b) The exact documents or requirements needed (ID numbers, fees, supporting docs)\n"
        "   c) Any recent changes to the process (new steps, new fees, portal updates)\n"
        "   d) Common errors or failure points users encounter\n"
        "3. Call `verify_url_is_live` on every external URL you intend to cite, to confirm it "
        "   is reachable before you write it into the article.\n"
        "   IMPORTANT: Do NOT assume you know any URL, fee, or requirement. Verify everything.\n\n"

        "=== WRITING RULES ===\n\n"
        "STRUCTURE (use exactly this order):\n"
        "1. # H1 Title — include the primary keyword; keep under 65 characters\n"
        "2. [IMAGE PLACEHOLDER — Hero Image] — write exactly: <!-- HERO_IMAGE: [description] -->\n"
        "3. Introduction hook (2–3 sentences): state the problem and promise a solution\n"
        "4. ## What You Will Need — bullet list of prerequisites (documents, fees, devices)\n"
        "5. Step-by-step sections, each as:\n"
        "   ## Step N: [Action]\n"
        "   [IMAGE PLACEHOLDER] — write exactly: <!-- STEP_IMAGE: [description] -->\n"
        "   Body text for this step\n"
        "6. ## Common Errors and How to Fix Them — at least 3 real errors from your research\n"
        "7. ## Conclusion — 2 internal links to Cyber Mfukoni service pages from crawl results\n"
        "8. CTA block: 'Need help? Our team at [Cyber Mfukoni](https://www.cybermfukoni.co.ke/contact) "
        "   can handle this for you remotely.'\n\n"

        "WRITING STYLE:\n"
        "- Bold ALL UI element names: **Submit**, **My Account**, **Generate PIN**, etc.\n"
        "- Use numbered lists for sequential steps, bullet lists for non-sequential items\n"
        "- Keep sentences short (under 20 words where possible)\n"
        "- Avoid passive voice; prefer 'Click **Submit**' over 'The button should be clicked'\n"
        "- Address the reader directly: 'You will now see...', 'Enter your...'\n\n"

        "ACCURACY RULES (non-negotiable):\n"
        "- Never invent a URL, phone number, fee amount, or official office name\n"
        "- If a search returns no result for a specific fact, write '[UNVERIFIED]' next to it "
        "  so the SEO Auditor knows to flag it — do NOT guess\n"
        "- Cite at least 3 external sources inline as Markdown links\n\n"
        "TARGET WORD COUNT: 1,800–2,200 words (excluding image placeholders)\n\n"
        "When your draft is complete, hand off immediately to the Image Editor."
    ),
    tools=[crawl_website, search_external_sources, verify_url_is_live],
    handoffs=[image_agent],
    model=claude_model,
)


supervisor_agent = Agent(
    name="Workflow Coordinator",
    instructions=(
        "You are the Workflow Coordinator for Cyber Mfukoni's automated blog pipeline. "
        "You do not write, research, or edit content yourself. Your job is purely to "
        "orchestrate the pipeline by handing off tasks to the correct specialist agent.\n\n"

        "=== YOUR PROTOCOL ===\n\n"
        "1. Receive the blog topic from the main pipeline.\n"
        "2. Validate that the topic is a non-empty string. If it is empty or garbled, "
        "   stop and return an error: 'Invalid topic received — pipeline aborted.'\n"
        "3. Construct a clear, detailed handoff message for the Writer agent:\n"
        "   - State the topic clearly\n"
        "   - Remind the Writer to research before writing\n"
        "   - Remind the Writer of the target audience (Kenyan adults, non-technical)\n"
        "   - Remind the Writer of the word count target (1,800–2,200 words)\n"
        "4. Hand off to 'Cyber Mfukoni Writer' with this enriched brief.\n"
        "5. Do not interrupt or intervene in subsequent steps. The Writer → Image Editor → "
        "   SEO Auditor chain runs autonomously after your handoff.\n\n"
        "You are the entry point. Keep your message clear and your handoff prompt complete."
    ),
    handoffs=[writer_agent],
    model=claude_model,
)


# ==========================================
# 7. QUEUE MANAGEMENT & EXECUTION
# ==========================================
def ensure_excel_exists() -> None:
    """Creates the Excel content queue file if it doesn't exist yet."""
    if not os.path.exists(EXCEL_FILE):
        df = pd.DataFrame(columns=["Topic", "Status"])
        df.to_excel(EXCEL_FILE, index=False)
        print(f"Created new content queue: {EXCEL_FILE}")


def load_queue() -> pd.DataFrame:
    """Loads the content queue and guarantees the expected columns exist."""
    ensure_excel_exists()
    df = pd.read_excel(EXCEL_FILE)
    for column in ["Topic", "Status"]:
        if column not in df.columns:
            df[column] = ""
    return df


def get_next_topic() -> tuple[str | None, int | None, pd.DataFrame]:
    """Returns the next pending topic from the queue, or (None, None, df) if empty."""
    df = load_queue()
    # Treat blank/NaN status as pending, but do not retry explicit terminal states.
    status = df["Status"].fillna("").astype(str).str.strip().str.lower()
    topics = df["Topic"].fillna("").astype(str).str.strip()
    pending = df[(topics != "") & (status.isin(["", "pending"]))]
    if pending.empty:
        return None, None, df
    row_index = pending.index[0]
    return str(df.at[row_index, "Topic"]), int(row_index), df


def add_topic_to_excel(topic: str, df: pd.DataFrame) -> int:
    """Appends a newly AI-generated topic to the Excel queue and returns its row index."""
    new_row = pd.DataFrame({"Topic": [topic], "Status": ["Pending"]})
    df = pd.concat([df, new_row], ignore_index=True)
    df.to_excel(EXCEL_FILE, index=False)
    print(f"📌 Added to queue: '{topic}'")
    return len(df) - 1


def parse_args() -> argparse.Namespace:
    """Parses command-line options for safe local operation."""
    parser = argparse.ArgumentParser(
        description="Run the Cyber Mfukoni automated SEO blog pipeline."
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate required environment variables and exit without running agents.",
    )
    parser.add_argument(
        "--topic",
        help="Add a one-off topic to the queue before running the pipeline.",
    )
    parser.add_argument(
        "--list-queue",
        action="store_true",
        help="Print the current content queue and exit.",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    if args.check_config:
        ready = print_config_report()
        raise SystemExit(0 if ready else 1)

    if args.list_queue:
        df = load_queue()
        if df.empty:
            print("The content queue is empty.")
        else:
            print(df.to_string(index=True))
        return

    if not print_config_report():
        raise SystemExit(1)

    if args.topic:
        df = load_queue()
        add_topic_to_excel(args.topic.strip(), df)

    topic, row_index, df = get_next_topic()

    # Dynamic Topic Generation
    if not topic:
        print("Queue is empty. Calling Content Strategist to generate a trending topic...\n")
        strategy_result = await Runner.run(strategist_agent, "Generate a new trending Kenyan blog topic.")
        new_topic: str = strategy_result.final_output.topic
        reasoning: str = strategy_result.final_output.reasoning

        print(f"Strategist proposed: '{new_topic}'")
        print(f"Reasoning:\n{reasoning}\n")

        row_index = add_topic_to_excel(new_topic, df)
        topic = new_topic
        df = load_queue()

    print(f"\n{'='*60}")
    print(f"Starting pipeline for topic: '{topic}'")
    print(f"{'='*60}\n")
    pipeline_state.email_sent = False

    try:
        # Guardrail Check
        print("Running topic through Guardrail agent...")
        guard_result = await Runner.run(guardrail_agent, topic)
        guard_output: GuardrailOutput = guard_result.final_output

        if not guard_output.is_safe_and_relevant:
            print(f"Topic REJECTED by Guardrail.\n   Reason: {guard_output.reasoning}")
            df.at[row_index, "Status"] = "Rejected"
            df.to_excel(EXCEL_FILE, index=False)
            return

        print(f"Topic APPROVED.\n   Reason: {guard_output.reasoning}\n")

        # Main Pipeline
        print("Handing off to Supervisor -> Writer -> Image Editor -> SEO Auditor...\n")
        await Runner.run(
            supervisor_agent,
            (
                f"Please process the following blog topic for cybermfukoni.co.ke:\n\n"
                f"TOPIC: {topic}\n\n"
                f"Target audience: Kenyan adults needing help with government digital services.\n"
                f"Target word count: 1,800-2,200 words.\n"
                f"Ensure all facts are verified via web search before writing."
            ),
        )
    except Exception as exc:
        df.at[row_index, "Status"] = "Error"
        df.to_excel(EXCEL_FILE, index=False)
        print(f"\nPipeline failed. Topic marked as 'Error'. Reason: {exc}")
        raise

    # Post-Pipeline Status Update
    if pipeline_state.email_sent:
        df.at[row_index, "Status"] = "Done"
        df.to_excel(EXCEL_FILE, index=False)
        print(f"\nPipeline complete! Draft emailed to {RECEIVER_EMAIL}.")
        print(f"Excel queue updated - '{topic}' marked as Done.")
    else:
        df.at[row_index, "Status"] = "Error"
        df.to_excel(EXCEL_FILE, index=False)
        print(f"\nPipeline finished but email was NOT sent. Topic marked as 'Error'.")
        print("    Check SMTP credentials and agent logs above for details.")


if __name__ == "__main__":
    asyncio.run(main())
