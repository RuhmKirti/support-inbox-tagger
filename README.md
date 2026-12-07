# Pehla Kadam support inbox: intent tagging and reply drafts

Beep task, Gen AI Tools & Automation. One Python script tags 200 WhatsApp support messages (Hinglish and English) with one of 8 intents using Gemini, drafts 10 replies that follow the reply policy, and works out the cost per 1,000 messages from the token counts the API reports.

Reviewed results in Google Sheets: https://docs.google.com/spreadsheets/d/1VuyJmCRDpchBnaWRomc22y1yrXyjwvCWr_mA-wg8csU/edit?usp=sharing

## Files

- `tag_messages.py`: the workflow. Standard library only, nothing to install.
- `prompts_used.txt`: the exact tagging and reply prompts.
- `results.csv`: the script's raw output (`message_id`, `intent`, `draft_reply`).
- `cost_summary.txt`: token counts and cost from the run.

## Run it

```
export GEMINI_API_KEY=your_key              # Windows PowerShell: $env:GEMINI_API_KEY="your_key"
python tag_messages.py support_messages_200.csv
```

## How it works

1. **Tagging.** Messages go to Gemini 3.1 Flash-Lite in batches of 25. A JSON schema forces exactly one of the 8 intents per message, and any message the model skips is sent again.
2. **Drafting.** One call per chosen message, with the full reply policy in the prompt. The script flags any reply of 60 words or more, or with emojis.
3. **Cost.** Every API response reports its input and output tokens. The script adds them up and multiplies by the paid-tier price.

## Cost per 1,000 messages

| Step | Tokens in this run | Cost per 1,000 |
|---|---|---|
| Tagging (200 messages, 8 calls) | 6,260 input + 4,341 output | $0.040 (about ₹3.80) |
| Drafting (10 replies, 10 calls) | 3,239 input + 448 output | $0.148 per 1,000 replies (about ₹13.90) |
| Tagging plus a draft for every message | | $0.189 (about ₹17.70) |

Prices: $0.25 per million input tokens and $1.50 per million output tokens (thinking included), paid tier, at ₹94 per dollar. I ran it on the free tier but priced it on the paid tier, because Google can use free-tier data to improve its products, which isn't acceptable for real student messages. Drafting costs almost 4 times more than tagging because each reply call sends the whole policy again; batching replies or caching the policy would cut that.

## Decisions and limits

- **Payment or access?** If money was deducted and the course didn't open, the tag is `payment_failed`, because the payment is the root problem. "Module 3 locked even after payment" has no complaint about the money, so it's `course_access`.
- **Certificate or job?** A message that mentions a certificate but asks about jobs is `job_guarantee_question`.
- **No intent for content bugs.** "Audio missing in lesson 4" and "videos are not loading" go to `course_access`. A real inbox needs an "other, needs a human" intent.
- **Gaps in the policy.** It has no rules for `login_issue` or `course_access`, so those drafts only ask for details and promise no fix or timeline.
- **Refund conditions.** The message alone can't show whether the 7-day and 30% conditions are met, so refund drafts state the rule and ask. A real setup would look up the order.
- **Review.** 2 of the 10 drafts needed fixing: M004 got an English reply to a Hinglish message, and M023 left out the course-switch option. Both are fixed in the Google Sheet; `results.csv` is the raw output.
- **The data.** The 200 messages are 40 templates with filler added, so accuracy here will be higher than on a real inbox.
- **Speed.** Free-tier calls sometimes took over 2 minutes, so the script retries timeouts.