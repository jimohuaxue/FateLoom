#!/usr/bin/env python3
"""Generate a long novel from a chapter-plan markdown via FateLoom local API.

The script is resumable:
- Existing completed chapters in the project are reused.
- Output chapters are wrapped in markers so append is idempotent.
- Narrative state is confirmed after each completed chapter when possible.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ChapterPlan:
    number: int
    title: str
    block: str
    novel_type: str = ""
    target_word_count: int | None = None
    requirement: str = ""
    characters: list[str] | None = None
    location: str = ""
    emotional_target: str = ""
    conflict_type: str = ""
    required_events: list[str] | None = None
    secrets_to_reveal: list[str] | None = None
    secrets_to_hide: list[str] | None = None
    foreshadowing_to_add: list[str] | None = None
    foreshadowing_to_payoff: list[str] | None = None
    ending_hook: str = ""


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def parse_bullets_or_text(section: str) -> list[str]:
    section = (section or "").strip()
    if not section:
        return []
    items: list[str] = []
    for line in section.splitlines():
        raw = line.strip()
        if not raw:
            continue
        m = re.match(r"^(?:[-*+]\s+|\d+[.)、]\s*)(.+)$", raw)
        items.append((m.group(1) if m else raw).strip())
    return items or [section]


def split_names(text: str) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    parts = re.split(r"[、,，/|；;\n]+", text)
    return [p.strip() for p in parts if p.strip()]


def section(block: str, name: str) -> str:
    m = re.search(rf"#### {re.escape(name)}\s*\n\n(.*?)(?=\n#### |\n### |\Z)", block, re.S)
    return m.group(1).strip() if m else ""


def parse_chapters(plan_text: str) -> list[ChapterPlan]:
    heading_re = re.compile(r"^### 第(\d+)章：(.+?)\s*$", re.M)
    matches = list(heading_re.finditer(plan_text))
    chapters: list[ChapterPlan] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(plan_text)
        block = plan_text[start:end]
        number = int(m.group(1))
        title = m.group(2).strip()
        novel_type_m = re.search(r"^- 小说类型：(.+)$", block, re.M)
        target_m = re.search(r"^- 目标字数：([0-9]+)", block, re.M)
        requirement = section(block, "章节要求")
        chapters.append(ChapterPlan(
            number=number,
            title=title,
            block=block.strip(),
            novel_type=novel_type_m.group(1).strip() if novel_type_m else "",
            target_word_count=int(target_m.group(1)) if target_m else None,
            requirement=requirement,
            characters=split_names(section(block, "出场角色")),
            location=section(block, "发生地点"),
            emotional_target=section(block, "情绪目标"),
            conflict_type=section(block, "冲突类型"),
            required_events=parse_bullets_or_text(section(block, "必须发生的事件")),
            secrets_to_reveal=parse_bullets_or_text(section(block, "本章要揭示的秘密")),
            secrets_to_hide=parse_bullets_or_text(section(block, "本章要隐藏的秘密")),
            foreshadowing_to_add=parse_bullets_or_text(section(block, "本章要埋下的伏笔")),
            foreshadowing_to_payoff=parse_bullets_or_text(section(block, "本章要回收的伏笔")),
            ending_hook=section(block, "章末钩子"),
        ))
    return chapters


def parse_volumes(plan_text: str) -> list[dict[str, Any]]:
    volumes: list[dict[str, Any]] = []
    vol_re = re.compile(r"^## 第(\d+)卷：(.+?)（第(\d+)-(\d+)章）", re.M)
    for m in vol_re.finditer(plan_text):
        volumes.append({
            "number": int(m.group(1)),
            "title": m.group(2).strip(),
            "start": int(m.group(3)),
            "end": int(m.group(4)),
        })
    return volumes


def volume_for(chapter_number: int, volumes: list[dict[str, Any]]) -> dict[str, Any] | None:
    for vol in volumes:
        if vol["start"] <= chapter_number <= vol["end"]:
            return vol
    return None


class FateLoomAPI:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> Any:
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {method} {path}: {body}") from exc
        except Exception as exc:
            raise RuntimeError(f"{method} {path} failed: {exc}") from exc
        if not body:
            return None
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid JSON from {method} {path}: {body[:500]}") from exc
        if isinstance(parsed, dict) and parsed.get("success") is False:
            raise RuntimeError(f"API error {method} {path}: {parsed.get('error') or parsed}")
        return parsed

    def list_chapters(self, project_id: str) -> list[dict[str, Any]]:
        data = self.request("GET", f"/api/novel/project/{project_id}/chapters", timeout=20)
        return data.get("data") or []

    def get_chapter(self, chapter_id: str) -> dict[str, Any]:
        data = self.request("GET", f"/api/novel/chapter/{chapter_id}", timeout=20)
        return data.get("data") or {}

    def generate_chapter(self, project_id: str, chapter_number: int, chapter_request: dict[str, Any]) -> tuple[str, str]:
        payload = {
            "project_id": project_id,
            "chapter_number": chapter_number,
            "chapter_request": chapter_request,
            "use_recommendation": False,
        }
        data = self.request("POST", "/api/novel/chapter/generate", payload, timeout=30)
        d = data.get("data") or {}
        return d["task_id"], d["chapter_id"]

    def regenerate_chapter(self, chapter_id: str, chapter_request: dict[str, Any]) -> str:
        payload = {
            "chapter_request": chapter_request,
            "version_reason": "automated fulltext generation retry",
        }
        data = self.request("POST", f"/api/novel/chapter/{chapter_id}/regenerate", payload, timeout=30)
        return (data.get("data") or {})["task_id"]

    def confirm_state(self, chapter_id: str) -> None:
        payload = {"merge_strategy": "merge", "reason": "automated fulltext generation"}
        self.request("POST", f"/api/novel/chapter/{chapter_id}/confirm-state", payload, timeout=60)


def chapter_request_from_plan(plan: ChapterPlan, word_count: int) -> dict[str, Any]:
    chapter_goal = []
    if plan.requirement:
        chapter_goal.append(plan.requirement)
    if plan.emotional_target:
        chapter_goal.append(plan.emotional_target)
    return {
        "chapter_number": plan.number,
        "chapter_title_hint": f"第{plan.number}章：{plan.title}",
        "source_plan_title": plan.title,
        "source_plan_target_word_count": plan.target_word_count,
        "novel_type": plan.novel_type,
        "chapter_goal": chapter_goal,
        "chapter_requirement": plan.requirement,
        "required_events": plan.required_events or [],
        "appearing_characters": plan.characters or [],
        "location": plan.location,
        "emotional_target": plan.emotional_target,
        "conflict_type": plan.conflict_type,
        "secrets_to_reveal": plan.secrets_to_reveal or [],
        "secrets_to_hide": plan.secrets_to_hide or [],
        "foreshadowing_to_add": plan.foreshadowing_to_add or [],
        "foreshadowing_to_payoff": plan.foreshadowing_to_payoff or [],
        "ending_hook": plan.ending_hook,
        "word_count": word_count,
        "min_word_count": max(800, int(word_count * 0.86)),
        "max_word_count": max(1000, int(word_count * 1.12)),
        "style_requirements": [
            "中文商业修仙爽文，节奏要快，冲突明确，避免空转。",
            "严格承接上一章，不重复已完成开局，不重置人物关系和叙事状态。",
            "每章正文约3500字，必须优先控制在3000-3900字；若素材很多，压缩重复动作和环境描写，不扩写支线。",
            "只输出本章需要揭示的信息，隐藏规划要求隐藏的底牌、上限、真实曲线和后续容器需求。",
            "保留误判、藏牌、复利成长的爽感；让吃亏尽量转化为资源、信息或下一章反杀条件。",
        ],
    }


def apply_quality_options(chapter_request: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    """Apply generation-mode options that are not part of the source chapter plan."""
    if args.strict_full_generation:
        chapter_request["strict_full_chapter_generation"] = True
        chapter_request["disable_chunked_generation"] = True
    if args.disable_chunked_fallback:
        chapter_request["disable_chunked_fallback"] = True
    if args.extra_style_requirement:
        chapter_request.setdefault("style_requirements", [])
        chapter_request["style_requirements"].extend(args.extra_style_requirement)
    return chapter_request


def output_has_chapter(output_path: Path, chapter_number: int) -> bool:
    if not output_path.exists():
        return False
    text = output_path.read_text(encoding="utf-8", errors="replace")
    # The high-quality continuation may target either the raw fulltext file
    # (fateloom-chapter markers) or the independently polished file
    # (fateloom-polished-chapter markers). Treat both as completed chapters so
    # resumable appends never overwrite or duplicate existing polished content.
    marker_names = ("fateloom-chapter", "fateloom-polished-chapter")
    return any(
        f"<!-- {marker}:{chapter_number} begin" in text
        and f"<!-- {marker}:{chapter_number} end" in text
        for marker in marker_names
    )


def output_has_volume(output_path: Path, volume_number: int) -> bool:
    if not output_path.exists():
        return False
    return f"<!-- fateloom-volume:{volume_number} -->" in output_path.read_text(encoding="utf-8", errors="replace")


def prepare_output(output_path: Path, project_id: str, plan_path: Path, start: int) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    existing = output_path.read_text(encoding="utf-8", errors="replace") if output_path.exists() else ""
    marker = "<!-- fateloom-fulltext-run"
    # Do not replace the independent polished file. It has its own run marker
    # and chapter markers, but is still a valid append target.
    if marker in existing or "<!-- fateloom-polish-run" in existing or "<!-- fateloom-polished-chapter:" in existing:
        return
    # Existing tiny placeholder is backed up then replaced with a managed file.
    if output_path.exists() and existing.strip():
        backup = output_path.with_name(output_path.name + f".bak_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}")
        backup.write_text(existing, encoding="utf-8")
    header = (
        "# FateLoom Generated Fulltext\n\n"
        f"<!-- fateloom-fulltext-run project_id={project_id} plan={plan_path} started_at={now_iso()} -->\n\n"
    )
    output_path.write_text(header, encoding="utf-8")


def append_chapter(output_path: Path, plan: ChapterPlan, chapter: dict[str, Any], volumes: list[dict[str, Any]]) -> None:
    if output_has_chapter(output_path, plan.number):
        return
    draft_text = (chapter.get("draft_text") or "").strip()
    if not draft_text:
        raise RuntimeError(f"chapter {plan.number} has empty draft_text")
    parts: list[str] = []
    vol = volume_for(plan.number, volumes)
    if vol and not output_has_volume(output_path, vol["number"]):
        parts.append(f"\n<!-- fateloom-volume:{vol['number']} -->\n## 第{vol['number']}卷：{vol['title']}（第{vol['start']}-{vol['end']}章）\n")
    title = str(chapter.get("title") or plan.title).strip()
    heading = title if re.match(rf"^第\s*{plan.number}\s*章", title) else f"第{plan.number}章：{title}"
    parts.append(
        f"\n<!-- fateloom-chapter:{plan.number} begin chapter_id={chapter.get('chapter_id','')} appended_at={now_iso()} -->\n"
        f"### {heading}\n\n"
        f"{draft_text}\n\n"
        f"<!-- fateloom-chapter:{plan.number} end -->\n"
    )
    with output_path.open("a", encoding="utf-8") as f:
        f.write("".join(parts))


def write_progress(progress_path: Path, data: dict[str, Any]) -> None:
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = progress_path.with_suffix(progress_path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(progress_path)


def find_chapter_by_number(chapters: list[dict[str, Any]], number: int) -> dict[str, Any] | None:
    for ch in chapters:
        try:
            if int(ch.get("chapter_number") or 0) == number:
                return ch
        except (TypeError, ValueError):
            continue
    return None


def wait_for_chapter(api: FateLoomAPI, chapter_id: str, timeout_seconds: int, poll_interval: int) -> dict[str, Any]:
    deadline = time.time() + timeout_seconds
    last_line = ""
    while time.time() < deadline:
        chapter = api.get_chapter(chapter_id)
        status = chapter.get("status")
        progress = chapter.get("progress")
        message = chapter.get("progress_message") or ""
        line = f"{now_iso()} chapter={chapter_id} status={status} progress={progress} message={message}"
        if line != last_line:
            print(line, flush=True)
            last_line = line
        if status in {"completed", "failed"}:
            return chapter
        time.sleep(poll_interval)
    raise TimeoutError(f"chapter {chapter_id} did not finish within {timeout_seconds}s")


def run(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    output_path = Path(args.output)
    progress_path = Path(args.progress) if args.progress else output_path.with_suffix(".progress.json")
    plan_text = plan_path.read_text(encoding="utf-8")
    chapters = parse_chapters(plan_text)
    volumes = parse_volumes(plan_text)
    selected = [ch for ch in chapters if args.start <= ch.number <= args.end]

    if args.dry_run:
        print(json.dumps({
            "plan": str(plan_path),
            "chapters_total": len(chapters),
            "volumes_total": len(volumes),
            "selected_total": len(selected),
            "first_selected": selected[0].__dict__ if selected else None,
            "last_selected": selected[-1].__dict__ if selected else None,
        }, ensure_ascii=False, indent=2, default=str))
        return 0

    prepare_output(output_path, args.project_id, plan_path, args.start)
    api = FateLoomAPI(args.backend_url)
    state: dict[str, Any] = {
        "project_id": args.project_id,
        "plan": str(plan_path),
        "output": str(output_path),
        "started_at": now_iso(),
        "updated_at": now_iso(),
        "start": args.start,
        "end": args.end,
        "word_count": args.word_count,
        "chapters": [],
    }
    if progress_path.exists():
        try:
            state = json.loads(progress_path.read_text(encoding="utf-8"))
            state.setdefault("chapters", [])
        except Exception:
            pass
    state.update({
        "project_id": args.project_id,
        "plan": str(plan_path),
        "output": str(output_path),
        "start": args.start,
        "end": args.end,
        "word_count": args.word_count,
        "updated_at": now_iso(),
        "finished": False,
    })
    write_progress(progress_path, state)

    for plan in selected:
        if output_has_chapter(output_path, plan.number):
            print(f"{now_iso()} skip chapter {plan.number}: already appended", flush=True)
            continue

        print(f"{now_iso()} === chapter {plan.number}/{args.end}: {plan.title} ===", flush=True)
        chapter_request = chapter_request_from_plan(plan, args.word_count)
        chapter_request = apply_quality_options(chapter_request, args)
        attempt = 0
        chapter: dict[str, Any] | None = None
        while attempt <= args.retries:
            attempt += 1
            chapters_now = api.list_chapters(args.project_id)
            existing = find_chapter_by_number(chapters_now, plan.number)
            try:
                if existing and existing.get("status") == "completed":
                    chapter_id = existing["chapter_id"]
                    print(f"{now_iso()} reuse completed chapter {chapter_id}", flush=True)
                    chapter = api.get_chapter(chapter_id)
                elif existing and existing.get("status") == "failed":
                    chapter_id = existing["chapter_id"]
                    print(f"{now_iso()} regenerate failed chapter {chapter_id} attempt={attempt}", flush=True)
                    api.regenerate_chapter(chapter_id, chapter_request)
                    chapter = wait_for_chapter(api, chapter_id, args.chapter_timeout, args.poll_interval)
                elif existing and existing.get("generation_task_id"):
                    chapter_id = existing["chapter_id"]
                    print(f"{now_iso()} attach running chapter {chapter_id}", flush=True)
                    chapter = wait_for_chapter(api, chapter_id, args.chapter_timeout, args.poll_interval)
                else:
                    task_id, chapter_id = api.generate_chapter(args.project_id, plan.number, chapter_request)
                    print(f"{now_iso()} started task={task_id} chapter_id={chapter_id}", flush=True)
                    chapter = wait_for_chapter(api, chapter_id, args.chapter_timeout, args.poll_interval)

                if chapter.get("status") == "completed":
                    break
                err = chapter.get("error") or "unknown failure"
                print(f"{now_iso()} chapter {plan.number} failed attempt={attempt}: {err}", flush=True)
                if attempt <= args.retries:
                    time.sleep(args.retry_sleep)
                    continue
                raise RuntimeError(err)
            except Exception as exc:
                print(f"{now_iso()} chapter {plan.number} exception attempt={attempt}: {exc}", flush=True)
                if attempt <= args.retries:
                    time.sleep(args.retry_sleep)
                    continue
                raise

        assert chapter is not None
        if chapter.get("narrative_state_update") and not chapter.get("narrative_state_confirmed"):
            try:
                print(f"{now_iso()} confirming narrative state chapter={chapter.get('chapter_id')}", flush=True)
                api.confirm_state(chapter["chapter_id"])
                chapter = api.get_chapter(chapter["chapter_id"])
            except Exception as exc:
                print(f"{now_iso()} warn: confirm-state failed chapter={chapter.get('chapter_id')}: {exc}", flush=True)

        append_chapter(output_path, plan, chapter, volumes)
        record = {
            "number": plan.number,
            "plan_title": plan.title,
            "chapter_id": chapter.get("chapter_id"),
            "generated_title": chapter.get("title"),
            "word_count": chapter.get("word_count") or len(chapter.get("draft_text") or ""),
            "status": chapter.get("status"),
            "appended_at": now_iso(),
        }
        state.setdefault("chapters", []).append(record)
        state["updated_at"] = now_iso()
        state["last_completed_chapter"] = plan.number
        write_progress(progress_path, state)
        print(f"{now_iso()} appended chapter {plan.number}: {record}", flush=True)

    state["updated_at"] = now_iso()
    state["finished"] = True
    write_progress(progress_path, state)
    print(f"{now_iso()} done output={output_path}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--progress", default="")
    parser.add_argument("--backend-url", default="http://127.0.0.1:5003")
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=270)
    parser.add_argument("--word-count", type=int, default=3500)
    parser.add_argument("--poll-interval", type=int, default=15)
    parser.add_argument("--chapter-timeout", type=int, default=3600)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--retry-sleep", type=int, default=120)
    parser.add_argument("--strict-full-generation", action="store_true",
                        help="Require full-chapter drafting; do not proactively split a chapter into scenes.")
    parser.add_argument("--disable-chunked-fallback", action="store_true",
                        help="If full-chapter drafting times out/fails, retry/fail instead of falling back to chunked scene stitching.")
    parser.add_argument("--extra-style-requirement", action="append", default=[],
                        help="Additional style requirement injected into every chapter request. Can be repeated.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
