"""Higher-level logic for the dynamic course platform.

This module sits on top of ``platform_db`` and provides seeding, course trees,
student-visible views, readiness, and small bilingual helpers. It does not
modify existing EduPilot modules.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any

from . import config, db, platform_db

logger = logging.getLogger(__name__)


def _material_topics() -> list[tuple]:
    """Load the generated CSE-4877 topic catalogue (never a hardcoded list)."""
    root = str(config.PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        from scripts.generate_ml_materials import TOPICS
        return list(TOPICS)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ML material catalogue unavailable: %s", exc)
        return []


def init_platform() -> None:
    """Initialise platform tables and seed default courses if needed."""
    platform_db.init_platform_db()
    seed_defaults()


def _exam_topics() -> list[dict[str, Any]]:
    """Load exam topics lazily; return [] if exam module is unavailable."""
    try:
        from . import exam  # local import - exam module is optional at runtime

        topics = exam.exam_topics()
        return topics if isinstance(topics, list) else []
    except Exception as exc:  # noqa: BLE001
        logger.warning("Exam topics unavailable during platform seed: %s", exc)
        return []


def _exam_mastery_key(title: str) -> str:
    """Return the exam mastery key for a topic title."""
    try:
        from . import exam

        return str(exam.mastery_key(title))
    except Exception:  # noqa: BLE001
        return f"exam::{title}"


def seed_defaults() -> None:
    """Seed default Python and ML courses when the platform has no courses.

    Idempotent: checks for existing courses/topics before inserting.
    """
    try:
        # Fast path: if both default courses already exist, skip heavy repair/seed.
        if platform_db.get_course("python-basics") and platform_db.get_course("cse-4877-ml"):
            return
        # Seeding is idempotent: each insert is guarded by an existence check.

        # --- Python Basics course ---
        py_course_id = "python-basics"
        py_segment_id = "python-core"
        if not platform_db.get_course(py_course_id):
            platform_db.create_course(
                course_id=py_course_id,
                name="Python Basics",
                code="PY",
                description="Core Python programming topics for beginners.",
                language_default="en",
                active=1,
                sort_order=0,
            )
        if not platform_db.get_segment(py_segment_id):
            platform_db.create_segment(
                segment_id=py_segment_id,
                course_id=py_course_id,
                name="Core Topics",
                sort_order=0,
                exam_marks=100,
                question_count=5,
                difficulty_mix='{"easy":40,"medium":40,"hard":20}',
                active=1,
            )

        topics_data = config.load_topics()
        py_topics = topics_data.get("topics", []) if isinstance(topics_data, dict) else []
        for index, topic in enumerate(py_topics):
            name = str(topic.get("name") or "").strip()
            if not name:
                continue
            topic_id = f"py::{db._slug(name)}" if hasattr(db, "_slug") else f"py::{index + 1}"
            if platform_db.get_course_topic(topic_id):
                continue
            platform_db.create_course_topic(
                topic_id=topic_id,
                segment_id=py_segment_id,
                course_id=py_course_id,
                title=name,
                sort_order=index,
                source_file="",
                approved=1,
                active=1,
            )

        # Attach the existing Python material files to the migrated topics.
        for topic in platform_db.list_course_topics(
            course_id=py_course_id, active_only=False, approved_only=False
        ):
            if str(topic.get("source_file") or "").strip():
                continue
            candidate = config.PROJECT_ROOT / "data" / "materials" / f"{db._slug(str(topic.get('title') or ''))}.md"
            if candidate.exists():
                platform_db.update_course_topic(
                    str(topic["id"]), source_file=candidate.name
                )

        # --- ML Exam Prep course ---
        ml_course_id = "ml-exam-prep"
        if not platform_db.get_course(ml_course_id):
            platform_db.create_course(
                course_id=ml_course_id,
                name="ML Exam Prep (CSE-4877)",
                code="CSE-4877",
                description=(
                    "IIUC 7th semester Machine Learning & Data Mining exam preparation "
                    "for CSE-4877."
                ),
                language_default="en",
                active=1,
                sort_order=1,
            )

        ml_segments = [
            {
                "id": "ml-midterm",
                "name": "Midterm — Chapters 1–3",
                "sort_order": 0,
            },
            {
                "id": "ml-final",
                "name": "Final — Chapters 4–7",
                "sort_order": 1,
            },
        ]
        for seg in ml_segments:
            if not platform_db.get_segment(seg["id"]):
                platform_db.create_segment(
                    segment_id=seg["id"],
                    course_id=ml_course_id,
                    name=seg["name"],
                    sort_order=seg["sort_order"],
                    exam_marks=100,
                    question_count=5,
                    difficulty_mix='{"easy":40,"medium":40,"hard":20}',
                    active=1,
                )

        # Course titles are first-class fields; older rows get a safe repair.
        for cid in (py_course_id, ml_course_id):
            course = platform_db.get_course(cid)
            if course and not str(course.get("title") or "").strip():
                platform_db.update_course(cid, title=str(course.get("name") or cid))

        # --- ML chapters and the granular topic catalogue --------------------
        # Chapters live inside the Midterm/Final segments. The seven chapter
        # summary topics seeded from exam_topics.json are kept for backwards
        # compatibility; the granular topics below are the teachable units.
        chapter_titles = {
            1: "Ch 1 — Introduction",
            2: "Ch 2 — Getting to Know Your Data",
            3: "Ch 3 — Data Preprocessing and Linear Regression",
            4: "Ch 4 — Data Warehouse and OLAP",
            5: "Ch 5 — Classification Basics",
            6: "Ch 6 — Classification Advanced",
            7: "Ch 7 — Cluster Analysis",
        }
        for number, title in chapter_titles.items():
            chapter_id = f"ml-ch{number}"
            segment_id = "ml-midterm" if number <= 3 else "ml-final"
            platform_db.create_chapter(
                chapter_id=chapter_id,
                course_id=ml_course_id,
                segment_id=segment_id,
                title=title,
                exam_part="Midterm" if number <= 3 else "Final",
                sort_order=number,
                active=1,
            )

        # Older builds had no chapter_id: attach the existing chapter topics.
        for topic in platform_db.list_course_topics(
            course_id=ml_course_id, active_only=False, approved_only=False
        ):
            match = re.search(r"ch(?:apter)?\s*(\d+)", str(topic.get("title") or "").lower())
            if match and not str(topic.get("chapter_id") or "").strip():
                platform_db.update_course_topic(
                    str(topic["id"]), chapter_id=f"ml-ch{match.group(1)}"
                )

        for entry in _material_topics():
            slug, number, short_title = entry[0], int(entry[1]), str(entry[2])
            topic_id = f"ml::{slug}"
            if platform_db.get_course_topic(topic_id):
                continue
            platform_db.create_course_topic(
                topic_id=topic_id,
                segment_id="ml-midterm" if number <= 3 else "ml-final",
                course_id=ml_course_id,
                title=f"Ch {number} — {short_title}",
                sort_order=number * 100 + len(slug) % 100,
                source_file=f"CSE-4877/{slug}.md",
                approved=1,
                active=1,
                chapter_id=f"ml-ch{number}",
                prerequisites="[]",
            )

        exam_topics = _exam_topics()
        for index, topic in enumerate(exam_topics):
            title = str(topic.get("name") or "").strip()
            if not title:
                continue
            group = str(topic.get("group") or "").strip()
            chapter = topic.get("chapter")
            segment_id = "ml-midterm" if "Midterm" in group else "ml-final"
            if group not in {"Midterm — Chapters 1–3", "Final — Chapters 4–7"}:
                # Fallback by chapter number if group text differs.
                try:
                    ch_num = int(chapter)
                    segment_id = "ml-midterm" if ch_num <= 3 else "ml-final"
                except Exception:  # noqa: BLE001
                    segment_id = "ml-final"
            topic_id = f"ml::{topic.get('id') or db._slug(title)}"
            if platform_db.get_course_topic(topic_id):
                continue
            try:
                ch_num = int(chapter) if chapter is not None else index + 1
            except Exception:  # noqa: BLE001
                ch_num = index + 1
            platform_db.create_course_topic(
                topic_id=topic_id,
                segment_id=segment_id,
                course_id=ml_course_id,
                title=title,
                sort_order=index,
                source_file=f"Chapter_{ch_num}.pdf",
                approved=1,
                active=1,
            )

        # Repair: ensure seeded ML topics are approved and have starter note content from materials.
        try:
            ml_topics = platform_db.list_course_topics(course_id=ml_course_id, active_only=False, approved_only=False)
            mat_dir = config.PROJECT_ROOT / "data" / "materials" / "CSE-4877"
            for t in ml_topics:
                tid = str(t.get("id") or "")
                title = str(t.get("title") or "")
                if not tid:
                    continue
                if not int(t.get("approved") or 0):
                    platform_db.update_course_topic(tid, approved=1, active=1)
                existing = platform_db.list_topic_content(tid, approved_only=False)
                if existing:
                    continue
                if mat_dir.exists():
                    matched = None
                    source_file = str(t.get("source_file") or "").strip()
                    if source_file and not source_file.lower().endswith(".pdf"):
                        candidate = mat_dir / Path(source_file).name
                        if candidate.exists():
                            matched = candidate
                    if matched is None:
                        m = re.search(r"ch(?:apter)?\s*(\d+)", title.lower())
                        ch_num_s = m.group(1) if m else ""
                        for f in sorted(mat_dir.glob("*.md")):
                            name_low = f.name.lower().replace('_','').replace('-','')
                            if ch_num_s and f"ch{ch_num_s}" in name_low:
                                matched = f
                                break
                    if matched:
                        txt = matched.read_text(encoding="utf-8", errors="ignore")
                        platform_db.upsert_topic_content(tid, "note", txt, approved=1)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not repair ML seed content: %s", exc)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not seed platform defaults: %s", exc)


def course_tree(course_id: str) -> dict[str, Any] | None:
    """Return a course with nested segments and topics."""
    try:
        course = platform_db.get_course(course_id)
        if not course:
            return None
        segments = platform_db.list_segments(course_id, active_only=False)
        nested_segments: list[dict[str, Any]] = []
        for seg in segments:
            topics = platform_db.list_course_topics(
                segment_id=str(seg.get("id")),
                course_id=course_id,
                active_only=False,
                approved_only=False,
            )
            seg_copy = dict(seg)
            seg_copy["topics"] = topics
            chapters = platform_db.list_chapters(
                course_id, segment_id=str(seg.get("id")), active_only=False
            )
            nested_chapters: list[dict[str, Any]] = []
            for chapter in chapters:
                chapter_copy = dict(chapter)
                chapter_copy["topics"] = [
                    dict(t)
                    for t in topics
                    if str(t.get("chapter_id") or "") == str(chapter.get("id") or "")
                ]
                nested_chapters.append(chapter_copy)
            seg_copy["chapters"] = nested_chapters
            nested_segments.append(seg_copy)
        result = dict(course)
        result["title"] = str(course.get("title") or course.get("name") or course_id)
        result["segments"] = nested_segments
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not build course tree for %s: %s", course_id, exc)
        return None


def student_visible_courses() -> list[dict[str, Any]]:
    """Return active courses with approved+active topics in active segments.

    Only active courses are returned. Segments are included when active. Topics
    are included when both active and approved, making them visible to students.
    """
    try:
        courses = platform_db.list_courses(active_only=True)
        visible: list[dict[str, Any]] = []
        for course in courses:
            course_id = str(course.get("id") or "")
            segments = platform_db.list_segments(course_id, active_only=True)
            visible_segments: list[dict[str, Any]] = []
            for seg in segments:
                topics = platform_db.list_course_topics(
                    segment_id=str(seg.get("id")),
                    course_id=course_id,
                    active_only=True,
                    approved_only=True,
                )
                seg_copy = dict(seg)
                seg_copy["topics"] = topics
                chapters = platform_db.list_chapters(
                    course_id, segment_id=str(seg.get("id")), active_only=True
                )
                nested_chapters: list[dict[str, Any]] = []
                for chapter in chapters:
                    chapter_copy = dict(chapter)
                    chapter_copy["topics"] = [
                        dict(t)
                        for t in topics
                        if str(t.get("chapter_id") or "") == str(chapter.get("id") or "")
                    ]
                    nested_chapters.append(chapter_copy)
                seg_copy["chapters"] = nested_chapters
                visible_segments.append(seg_copy)
            course_copy = dict(course)
            course_copy["title"] = str(course.get("title") or course.get("name") or course_id)
            course_copy["segments"] = visible_segments
            visible.append(course_copy)
        return visible
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not build student visible courses: %s", exc)
        return []


def approved_content_for_topic(topic_id: str) -> dict[str, list[dict[str, Any]]]:
    """Return approved notes/examples/important_questions for a topic."""
    try:
        rows = platform_db.list_topic_content(topic_id, approved_only=True)
        grouped: dict[str, list[dict[str, Any]]] = {
            "notes": [],
            "examples": [],
            "important_questions": [],
        }
        kind_map = {
            "note": "notes",
            "notes": "notes",
            "example": "examples",
            "examples": "examples",
            "important_question": "important_questions",
            "important_questions": "important_questions",
        }
        for row in rows:
            kind = str(row.get("kind") or "").strip().lower()
            bucket = kind_map.get(kind)
            if bucket:
                grouped[bucket].append(dict(row))
        return grouped
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not load approved content for %s: %s", topic_id, exc)
        return {"notes": [], "examples": [], "important_questions": []}


def _mastery_for_topic(student_id: str, course_id: str, title: str, mastery_map: dict[str, Any]) -> float:
    """Resolve mastery value for a course topic title."""
    try:
        cid = str(course_id)
        if cid == "ml-exam-prep":
            key = _exam_mastery_key(title)
            raw = mastery_map.get(key, 0.0)
        elif cid == "python-basics":
            raw = mastery_map.get(str(title), 0.0)
        else:
            key = f"course::{cid}::{title}"
            raw = mastery_map.get(key, mastery_map.get(str(title), 0.0))
        value = float(raw)
        if value != value:  # NaN
            return 0.0
        return min(1.0, max(0.0, value))
    except Exception:  # noqa: BLE001
        return 0.0


def readiness_for_course(student_id: str, course_id: str) -> dict[str, Any]:
    """Compute per-segment and overall readiness from stored mastery.

    For Python course topics, plain topic names are used as mastery keys.
    For ML exam prep, exam-namespaced keys are used.
    """
    try:
        course = platform_db.get_course(course_id)
        if not course:
            return {
                "course_id": str(course_id),
                "segments": [],
                "overall_percent": 0.0,
            }
        try:
            mastery_map = db.get_mastery(str(student_id)) or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read mastery for %s: %s", student_id, exc)
            mastery_map = {}

        segments = platform_db.list_segments(course_id, active_only=False)
        segment_results: list[dict[str, Any]] = []
        all_topic_percents: list[float] = []

        for seg in segments:
            seg_id = str(seg.get("id") or "")
            topics = platform_db.list_course_topics(
                segment_id=seg_id,
                course_id=course_id,
                active_only=True,
                approved_only=False,
            )
            topic_results: list[dict[str, Any]] = []
            for topic in topics:
                title = str(topic.get("title") or "")
                mastery = _mastery_for_topic(student_id, course_id, title, mastery_map)
                percent = round(mastery * 100.0, 2)
                weak = mastery < float(getattr(config, "WEAK_THRESHOLD", 0.6))
                topic_results.append(
                    {
                        "id": str(topic.get("id") or ""),
                        "title": title,
                        "mastery": mastery,
                        "percent": percent,
                        "weak": bool(weak),
                    }
                )
                all_topic_percents.append(percent)

            seg_avg = (
                sum(t["percent"] for t in topic_results) / len(topic_results)
                if topic_results
                else 0.0
            )
            segment_results.append(
                {
                    "id": seg_id,
                    "name": str(seg.get("name") or ""),
                    "average": round(seg_avg / 100.0, 4),
                    "percent": round(seg_avg, 2),
                    "topics": topic_results,
                }
            )

        overall = (
            sum(all_topic_percents) / len(all_topic_percents) if all_topic_percents else 0.0
        )
        return {
            "course_id": str(course_id),
            "segments": segment_results,
            "overall_percent": round(overall, 2),
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not compute readiness for %s/%s: %s", student_id, course_id, exc)
        return {
            "course_id": str(course_id),
            "segments": [],
            "overall_percent": 0.0,
        }


def detect_lang(text: str) -> str:
    """Detect language as 'bn' if Bengali Unicode block is present, else 'en'."""
    try:
        for ch in str(text or ""):
            if "\u0980" <= ch <= "\u09ff":
                return "bn"
    except Exception:  # noqa: BLE001
        return "en"
    return "en"


def bilingual_text(text_en: str, text_bn: str, lang: str) -> str:
    """Return text in requested language, falling back sensibly."""
    lang_norm = str(lang or "en").strip().lower()
    en = str(text_en or "")
    bn = str(text_bn or "")
    if lang_norm.startswith("bn"):
        return bn or en
    return en or bn