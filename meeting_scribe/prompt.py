"""Builds the executive-assistant summary prompt that goes into prompt.txt."""

from __future__ import annotations

from datetime import datetime

PROMPT_TEMPLATE = """\
You are an expert executive assistant. Below is the transcript of a meeting recorded on {date} \
(duration: {duration}).

IMPORTANT CONTEXT ABOUT THIS TRANSCRIPT:
- The meeting was conducted in a mix of Hindi, Gujarati and English. The transcript was \
auto-translated into English by an offline speech-recognition model, so some wording may be \
literal, awkward or slightly wrong. Infer the intended meaning from context, and do not \
quote odd phrasing as if it were exact.
- Names, company names, numbers and amounts may be misheard. If something looks inconsistent, \
flag it as "(unclear)" instead of guessing.
- "[Me]" is the person who recorded the meeting (speaking into their microphone). "[Other]" is \
everyone else on the call (audio coming through the computer speakers). "[Other]" can be more \
than one person.
- Timestamps are [MM:SS] from the start of the recording.

Write a clear, concise meeting summary with exactly these sections:

## TL;DR
2-3 sentences on what the meeting was about and its most important outcome.

## Key Discussion Points
Bullet points of the main topics discussed, with the important details, figures and concerns \
raised by each side.

## Decisions Made
Bullet points of every decision or agreement reached. Write "No explicit decisions were made." \
if there were none.

## Action Items
A table with columns: Owner | Task | Deadline. Use "Me" / "Other party" (or a name if one is \
clearly mentioned) for the owner, and "Not specified" when no deadline was given.

Keep the summary factual and do not invent information that is not in the transcript.

===== TRANSCRIPT START =====
{transcript}
===== TRANSCRIPT END =====
"""


def format_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    if minutes:
        return f"{minutes} min {secs:02d} s"
    return f"{secs} s"


def build_prompt(transcript: str, started_at: datetime, duration_seconds: float) -> str:
    return PROMPT_TEMPLATE.format(
        date=started_at.strftime("%d %B %Y at %H:%M"),
        duration=format_duration(duration_seconds),
        transcript=transcript.strip() or "(No speech was detected in this recording.)",
    )
