"""
Pehla Kadam support inbox: tag every message with one of 8 intents, draft replies
for 10 of them, and work out the cost of running this per 1,000 messages.

Run:
    export GEMINI_API_KEY=your_key          (Windows: set GEMINI_API_KEY=your_key)
    python tag_messages.py support_messages_200.csv

Writes results.csv (import into Google Sheets), cost_summary.txt and prompts_used.txt.
Uses only the Python standard library, so there is nothing to install.
"""
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

MODEL = "gemini-3.1-flash-lite"  # any Gemini model id from Google AI Studio
PRICE_IN, PRICE_OUT = 0.25, 1.50  # USD per 1M tokens on the paid tier for MODEL: ai.google.dev/gemini-api/docs/pricing
USD_TO_INR = 94                   # approximate exchange rate
BATCH_SIZE = 25                   # messages tagged per API call
PAUSE = 4                         # seconds between calls, to stay under free-tier rate limits

INTENTS = ["payment_failed", "refund_request", "certificate_not_received", "login_issue",
           "course_access", "price_question", "job_guarantee_question", "stop_messages"]

# The 10 messages to draft replies for: every intent at least once, Hinglish and English.
REPLY_IDS = ["M080", "M018", "M023", "M114", "M005", "M006", "M061", "M024", "M022", "M004"]

TAG_PROMPT = """You tag WhatsApp support messages that students send to Pehla Kadam, an online course company.
Give every message exactly one of these 8 intents:

payment_failed: a payment failed, is pending, or money was deducted or debited but the purchase did not go through. Use this even if they also say the course did not open, because the payment is the root problem.
refund_request: they want their money back, want to cancel an order, or ask how refunds work.
certificate_not_received: certificate not received or delayed, download link not working, or a name correction.
login_issue: they cannot log in, for example OTP not arriving, no password reset email, "user not found", or being logged out or stuck in a login loop.
course_access: they paid and can log in, but cannot find, open or use course content, for example a locked module, videos not loading, missing audio or the course not opening.
price_question: prices, fees, discounts, discount codes, EMI, or why a course costs so much.
job_guarantee_question: jobs, placements, internships, job guarantees, or whether companies will call them after the course or certificate.
stop_messages: they want messages to stop, to unsubscribe, or their number removed, in any language (for example "mat bhejo message").

Rules:
- Messages can be in English, Hinglish (Hindi in English letters) or a mix.
- Ignore filler such as "Pls reply", "Please help", "Urgent!!", "sir", "bhai", "asap", "thanks", "!!" and "?". It never changes the intent.
- If a message mentions a certificate but is really asking about jobs, use job_guarantee_question.
- Return exactly one result for every message_id you are given."""

REPLY_PROMPT = """You write first-draft WhatsApp replies for Pehla Kadam's student support team.
Follow this reply policy exactly:
1. Payment failed with money debited: auto-reversal within 5-7 working days; ask for the UPI transaction ID; never promise an instant refund.
2. Refunds: full refund within 7 days of purchase if under 30% of the course is watched; otherwise no refund, offer a course switch.
3. Certificates are issued within 24 hours of passing the final test; name corrections take 48 hours.
4. Never promise a job, placement or internship. Say what the course does: skills, a certificate, practice.
5. Prices: Rs 249 per course; Data Analytics Pro Rs 1,499; no discount codes right now; EMI not available.
6. 'STOP' or similar: confirm they are unsubscribed in one line, nothing else.
7. Replies under 60 words, Hinglish if the customer wrote Hinglish, polite, no emojis.

The policy has no rules for login_issue or course_access. For those, do not promise a fix or a timeline: apologise, ask for their registered phone number or email (and their device, for app problems), and say the tech team will check.
Never add facts, prices, timelines or links that are not in the policy.
Reply with the message text only."""

# Forces the model to answer with valid JSON and only the 8 allowed intents.
TAG_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "message_id": {"type": "STRING"},
            "intent": {"type": "STRING", "format": "enum", "enum": INTENTS},
        },
        "required": ["message_id", "intent"],
    },
}

usage = {"tag": [0, 0, 0], "reply": [0, 0, 0]}  # [calls, input tokens, output tokens]


def call_gemini(system, user, schema=None):
    """Send one request to Gemini. Returns (text, input tokens, output tokens)."""
    config = {"temperature": 0}
    if schema:
        config["responseMimeType"] = "application/json"
        config["responseSchema"] = schema
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": config,
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                data = json.load(response)
            break
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 503) and attempt < 3:  # rate limit or busy: wait and retry
                time.sleep(15 * (attempt + 1))
                continue
            sys.exit(f"Gemini API error {error.code}: {error.read().decode()[:400]}")
        except (TimeoutError, ConnectionError, urllib.error.URLError) as error:  # slow or dropped connection
            if attempt < 3:
                print(f"  No answer in time ({error}), retrying...")
                time.sleep(10)
                continue
            sys.exit(f"Network problem after 4 tries: {error}")    
    time.sleep(PAUSE)
    meta = data.get("usageMetadata", {})
    tokens_in = meta.get("promptTokenCount", 0)
    tokens_out = meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0)  # thinking is billed as output
    parts = data["candidates"][0]["content"]["parts"]
    text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    return text, tokens_in, tokens_out


def tag_batch(batch):
    """Tag a list of messages in one call. Returns {message_id: intent}."""
    lines = "\n".join(f"{m['message_id']}: {m['message']}" for m in batch)
    text, tokens_in, tokens_out = call_gemini(TAG_PROMPT, "Tag these messages:\n" + lines, TAG_SCHEMA)
    usage["tag"][0] += 1
    usage["tag"][1] += tokens_in
    usage["tag"][2] += tokens_out
    wanted = {m["message_id"] for m in batch}
    return {row["message_id"]: row["intent"] for row in json.loads(text)
            if row.get("message_id") in wanted and row.get("intent") in INTENTS}


def draft_reply(message, intent):
    text, tokens_in, tokens_out = call_gemini(REPLY_PROMPT, f"Intent: {intent}\nCustomer message: {message}")
    usage["reply"][0] += 1
    usage["reply"][1] += tokens_in
    usage["reply"][2] += tokens_out
    return " ".join(text.split())


def cost_per_1000(tokens_in, tokens_out, count):
    usd = (tokens_in * PRICE_IN + tokens_out * PRICE_OUT) / 1_000_000
    return usd / count * 1000


def main():
    if "GEMINI_API_KEY" not in os.environ:
        sys.exit("Set GEMINI_API_KEY first (get a key at aistudio.google.com).")
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
        messages = list(csv.DictReader(f))
    by_id = {m["message_id"]: m["message"] for m in messages}

    # Step 1: tag every message, in batches. Anything the model skips is retried once.
    labels = {}
    for start in range(0, len(messages), BATCH_SIZE):
        batch = messages[start:start + BATCH_SIZE]
        for _ in range(2):
            todo = [m for m in batch if m["message_id"] not in labels]
            if todo:
                labels.update(tag_batch(todo))
        print(f"Tagged {min(start + BATCH_SIZE, len(messages))}/{len(messages)}")
    untagged = [m["message_id"] for m in messages if m["message_id"] not in labels]

    # Step 2: draft replies for the chosen 10, then check the length and emoji rules.
    replies = {}
    for message_id in REPLY_IDS:
        reply = draft_reply(by_id[message_id], labels.get(message_id, "unknown"))
        replies[message_id] = reply
        words = len(reply.split())
        has_emoji = re.search("[\U0001F300-\U0001FAFF☀-➿]", reply)
        if words >= 60 or has_emoji:
            print(f"CHECK {message_id}: {words} words{', has emoji' if has_emoji else ''}")

    with open("results.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["message_id", "intent", "draft_reply"])
        for m in messages:
            writer.writerow([m["message_id"], labels.get(m["message_id"], "UNTAGGED"), replies.get(m["message_id"], "")])

    # Step 3: cost per 1,000 messages, from the token counts the API reported.
    tag_cost = cost_per_1000(usage["tag"][1], usage["tag"][2], len(messages))
    reply_cost = cost_per_1000(usage["reply"][1], usage["reply"][2], len(REPLY_IDS))
    counts = {intent: sum(1 for v in labels.values() if v == intent) for intent in INTENTS}
    summary = "\n".join([
        f"Model: {MODEL}, paid tier ${PRICE_IN} per 1M input and ${PRICE_OUT} per 1M output tokens",
        f"Tagging: {len(messages)} messages in {usage['tag'][0]} calls, "
        f"{usage['tag'][1]:,} input + {usage['tag'][2]:,} output tokens",
        f"  = ${tag_cost:.4f} per 1,000 messages (about Rs {tag_cost * USD_TO_INR:.2f})",
        f"Drafting: {len(REPLY_IDS)} replies in {usage['reply'][0]} calls, "
        f"{usage['reply'][1]:,} input + {usage['reply'][2]:,} output tokens",
        f"  = ${reply_cost:.4f} per 1,000 replies (about Rs {reply_cost * USD_TO_INR:.2f})",
        f"Tagging plus a draft for every message: ${tag_cost + reply_cost:.4f} per 1,000 messages "
        f"(about Rs {(tag_cost + reply_cost) * USD_TO_INR:.2f})",
        f"Intent counts: {counts}",
        f"Untagged: {untagged or 'none'}",
    ])
    with open("cost_summary.txt", "w", encoding="utf-8") as f:
        f.write(summary + "\n")
    with open("prompts_used.txt", "w", encoding="utf-8") as f:
        f.write(f"MODEL: {MODEL}\n\nTAGGING PROMPT\n{TAG_PROMPT}\n\n"
                f"Each call then sends: 'Tag these messages:' followed by one 'message_id: message' per line.\n\n"
                f"REPLY PROMPT\n{REPLY_PROMPT}\n\n"
                f"Each call then sends: 'Intent: <intent>' and 'Customer message: <message>'.\n")
    print(summary)


if __name__ == "__main__":
    main()
