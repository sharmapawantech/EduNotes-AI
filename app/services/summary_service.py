"""Optional video summary & chapter generation using existing chunks and Groq LLM.

Summarization is strictly non-fatal: if the LLM is unavailable or fails,
the video pipeline still completes cleanly and returns ``None`` / empty chapters.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Optional

from app.config import get_settings

logger = logging.getLogger(__name__)


def _format_ts(seconds: float) -> str:
    total = max(0, int(seconds or 0))
    hours = total // 3600
    mins = (total % 3600) // 60
    secs = total % 60
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def group_chunks_for_chapters(
    chunks: list[dict[str, Any]],
    *,
    group_minutes: int = 5,
    max_groups: int = 12,
) -> list[dict[str, Any]]:
    """Group timestamped chunks into chapter-sized windows to minimize LLM calls."""
    if not chunks:
        return []
    window_sec = max(60, group_minutes * 60)
    groups: list[dict[str, Any]] = []
    current_start = float(chunks[0].get("start_seconds") or 0.0)
    current_end = current_start
    current_texts: list[str] = []

    for chunk in chunks:
        start = float(chunk.get("start_seconds") or current_end)
        end = float(chunk.get("end_seconds") or start)
        text = str(chunk.get("text") or "").strip()
        if not text:
            continue
        if current_texts and (start - current_start >= window_sec) and len(groups) < max_groups - 1:
            groups.append(
                {
                    "start_seconds": round(current_start, 2),
                    "end_seconds": round(max(current_end, current_start), 2),
                    "text": " ".join(current_texts)[:1800],
                }
            )
            current_start = start
            current_texts = []
        current_texts.append(text)
        current_end = max(current_end, end)

    if current_texts:
        groups.append(
            {
                "start_seconds": round(current_start, 2),
                "end_seconds": round(max(current_end, current_start), 2),
                "text": " ".join(current_texts)[:1800],
            }
        )
    return groups


def _extract_json(raw: str) -> Optional[dict[str, Any]]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _generate_sync(
    *,
    title: str,
    groups: list[dict[str, Any]],
    api_key: str,
    model: str,
) -> tuple[str, list[dict[str, Any]]]:
    from groq import Groq

    client = Groq(api_key=api_key)
    segments_block = "\n\n".join(
        f"[{_format_ts(g['start_seconds'])} - {_format_ts(g['end_seconds'])}] (start={g['start_seconds']}s, end={g['end_seconds']}s)\n{g['text']}"
        for g in groups
    )
    prompt = f"""You are an educational content analyst. Summarize the video "{title}" and generate concise chapters strictly based on the transcript windows below.

Transcript windows:
{segments_block}

Return ONLY valid JSON with this exact shape:
{{
  "summary": "A clear 3-5 sentence overview of what the video teaches, strictly grounded in the transcript.",
  "chapters": [
    {{
      "title": "Short descriptive title (3-7 words)",
      "start_seconds": 0,
      "end_seconds": 120,
      "description": "One concise sentence describing what is covered."
    }}
  ]
}}

Rules:
- Use only facts present in the transcript windows.
- Create one chapter per meaningful topic transition (at most {len(groups)} chapters).
- Keep start_seconds within the video's timestamps.
"""
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=900,
        temperature=0.2,
    )
    content = (response.choices[0].message.content or "").strip()
    parsed = _extract_json(content)
    if not parsed:
        raise ValueError("LLM did not return valid JSON for summary/chapters.")

    summary = str(parsed.get("summary") or "").strip()
    raw_chapters = parsed.get("chapters") or []
    chapters: list[dict[str, Any]] = []
    if isinstance(raw_chapters, list):
        for ch in raw_chapters:
            if not isinstance(ch, dict):
                continue
            ch_title = str(ch.get("title") or "").strip()
            if not ch_title:
                continue
            try:
                start_s = max(0.0, float(ch.get("start_seconds", 0.0)))
                end_s = max(start_s, float(ch.get("end_seconds", start_s)))
            except (TypeError, ValueError):
                continue
            chapters.append(
                {
                    "title": ch_title[:120],
                    "start_seconds": round(start_s, 2),
                    "end_seconds": round(end_s, 2),
                    "description": str(ch.get("description") or "").strip()[:300],
                }
            )
    chapters.sort(key=lambda item: item["start_seconds"])
    return summary, chapters


def _fallback_summary_and_chapters(
    *,
    title: str,
    groups: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Deterministic fallback summary/chapters built purely from real transcript text."""
    if not groups:
        return "", []
    first_excerpt = groups[0]["text"][:320].strip()
    if len(groups[0]["text"]) > 320:
        first_excerpt += "..."
    summary = f'Auto-generated overview for "{title}": {first_excerpt}'
    chapters = []
    for idx, grp in enumerate(groups, start=1):
        snippet = grp["text"][:140].strip()
        if len(grp["text"]) > 140:
            snippet += "..."
        chapters.append(
            {
                "title": f"Section {idx} ({_format_ts(grp['start_seconds'])})",
                "start_seconds": grp["start_seconds"],
                "end_seconds": grp["end_seconds"],
                "description": snippet,
            }
        )
    return summary, chapters


async def generate_summary_and_chapters(
    *,
    title: str,
    chunks: list[dict[str, Any]],
    allow_fallback: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    """Generate summary and chapter metadata for a video from its transcript chunks."""
    settings = get_settings()
    groups = group_chunks_for_chapters(
        chunks,
        group_minutes=settings.pipeline.chapter_group_minutes,
        max_groups=min(settings.pipeline.summary_max_chunks_per_call, 12),
    )
    if not groups:
        return "", []

    api_key = settings.llm.api_key.get_secret_value()
    model = settings.llm.model
    if not api_key or "replace-with" in api_key:
        if allow_fallback:
            return _fallback_summary_and_chapters(title=title, groups=groups)
        raise RuntimeError("LLM API key is not configured.")

    try:
        return await asyncio.to_thread(
            _generate_sync,
            title=title,
            groups=groups,
            api_key=api_key,
            model=model,
        )
    except Exception as exc:  # noqa: BLE001 - summary generation must be optional/non-fatal
        logger.warning("Summary/chapter LLM call failed for '%s': %s", title, exc)
        if allow_fallback:
            return _fallback_summary_and_chapters(title=title, groups=groups)
        raise
