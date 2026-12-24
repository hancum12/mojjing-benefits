#!/usr/bin/env python3
"""모찡의 혜택 보따리 — 매일 자동 갱신 스크립트 (Python 3 표준 라이브러리만 사용)

하는 일
  1. data/events.json 을 읽는다.
  2. Asia/Seoul 기준 '오늘' 날짜를 구한다.
  3. 마감일(end)이 오늘보다 이전인 혜택을 제거한다.  (end < today)
  4. SOURCES 에 enabled=True 로 등록된 공개 소스가 있으면 새 혜택을 모아 합친다.
     - 소스 하나가 막히거나 형식이 바뀌어도 예외를 삼키고 나머지는 그대로 진행한다.
  5. updated_at 을 오늘 날짜(YYYY-MM-DD)로 갱신해 data/events.json 에 저장한다.

설계 원칙
  - API 키 0개, 로그인·스크래핑 없음. 누구나 로그인 없이 볼 수 있는 공개 페이지/RSS만 소스로 등록한다.
  - 새 이벤트는 '요약 + 공식 링크'만 담는다. 실제 응모는 공식 앱/웹에서 사용자가 직접 한다.

새 소스 추가 방법 (SOURCES)
  SOURCES = [
      {
          "name": "○○은행 공개 이벤트 RSS",
          "url": "https://example.com/events.rss",
          "parser": "parse_rss_items",   # 아래 PARSERS 의 이름
          "enabled": True,               # 준비되면 True 로
          "defaults": {                  # parser 가 채워 주지 않는 필드의 기본값
              "cat": "bank", "catLabel": "은행", "org": "○○은행",
              "type": "응모·추첨", "quick": False, "pick": False,
              "benefit": "", "cond": "공식 안내 확인",
          },
      },
  ]
  - parser 는 텍스트(HTML/RSS)를 받아 dict 목록을 돌려주는 함수다. dict 에는 최소한
    title, url, end(YYYY-MM-DD) 가 있어야 하고, 나머지는 defaults 로 채워진다.
  - 사이트 구조에 맞는 parser 를 PARSERS 에 추가하고 SOURCES 에서 이름으로 고르면 된다.
  - 실패해도 파일은 절대 깨지지 않는다: 타임아웃·HTTP 오류·파싱 오류는 경고만 찍고 건너뛴다.

로컬 실행
  python3 scripts/update_events.py              # 실제로 갱신
  python3 scripts/update_events.py --dry-run    # 파일은 쓰지 않고 결과만 확인
  python3 scripts/update_events.py --date 2026-12-31   # 기준일 지정(테스트용)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    KST = ZoneInfo("Asia/Seoul")
except Exception:  # tzdata 가 없는 환경(일부 Windows) 대비
    KST = timezone(timedelta(hours=9))

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "events.json"
USER_AGENT = "mojjing-benefits-daily-update/1.0 (+https://github.com/hancum12/mojjing-benefits)"

REQUIRED_FIELDS = ("id", "cat", "catLabel", "org", "title", "benefit", "cond", "end", "type", "quick", "pick", "url")
VALID_CATS = {"bank": "은행", "card": "카드", "tel": "통신", "life": "생활"}

# ─────────────────────────────────────────────────────────────────────────────
# 확장 지점: 공개(로그인 불필요) 소스 목록
#   지금은 자동 수집 소스가 없다. 아래 예시처럼 공개 페이지/RSS를 등록하면 매일 함께 반영된다.
#   enabled=False 인 소스는 무시된다.
# ─────────────────────────────────────────────────────────────────────────────
SOURCES = [
    {
        "name": "예시) 공개 이벤트 RSS — 사용하려면 url 을 실제 주소로 바꾸고 enabled=True",
        "url": "https://example.com/events.rss",
        "parser": "parse_rss_items",
        "enabled": False,
        "timeout": 15,
        "defaults": {
            "cat": "bank",
            "catLabel": "은행",
            "org": "예시 기관",
            "type": "응모·추첨",
            "quick": False,
            "pick": False,
            "benefit": "",
            "cond": "공식 안내 확인",
        },
    },
]


# ─────────────────────────────────────────────────────────────────────────────
# 날짜 유틸
# ─────────────────────────────────────────────────────────────────────────────
def today_kst() -> date:
    """Asia/Seoul 기준 오늘 날짜."""
    return datetime.now(KST).date()


def parse_date(value) -> date | None:
    """'YYYY-MM-DD' (또는 앞 10글자가 날짜인 문자열)을 date 로. 실패하면 None."""
    if isinstance(value, date):
        return value
    m = re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# 소스 파서
# ─────────────────────────────────────────────────────────────────────────────
def fetch_text(url: str, timeout: int = 15) -> str:
    """공개 URL을 GET으로 읽어 텍스트로 반환. 실패하면 예외를 던진다(호출부에서 처리)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as res:  # noqa: S310 - 공개 http(s) 소스 전용
        charset = res.headers.get_content_charset() or "utf-8"
        return res.read().decode(charset, errors="replace")


def parse_rss_items(text: str, src: dict | None = None) -> list[dict]:
    """공개 RSS 2.0 / Atom 피드에서 항목(title, link, summary, published)을 뽑는다.

    날짜는 피드 형식이 제각각이라 여기서는 원문 문자열 그대로 넘긴다.
    실제 이벤트 필드(end 등)는 소스별 parser 또는 defaults 가 채운다.
    """
    items: list[dict] = []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return items

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    for node in root.iter():
        if local(node.tag) not in ("item", "entry"):
            continue
        fields: dict[str, str] = {}
        for child in node:
            name = local(child.tag)
            if name == "link":
                href = child.attrib.get("href")
                value = (child.text or "").strip() if not href else href.strip()
            else:
                value = "".join(child.itertext()).strip()
            if value and name not in fields:
                fields[name] = value
        link = fields.get("link", "")
        published = fields.get("pubDate") or fields.get("published") or fields.get("updated") or ""
        if not fields.get("title") or not link:
            continue
        items.append({
            "title": fields.get("title", ""),
            "url": link,
            "summary": fields.get("description") or fields.get("summary") or "",
            "published": published,
        })
    return items


PARSERS = {
    "parse_rss_items": parse_rss_items,
}


# ─────────────────────────────────────────────────────────────────────────────
# 이벤트 정리·병합
# ─────────────────────────────────────────────────────────────────────────────
def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def normalize_event(raw: dict, fallback_check: bool = True) -> dict | None:
    """이벤트 dict 를 data/events.json 스키마로 정리. 필수 값이 없으면 None."""
    if not isinstance(raw, dict):
        return None
    ev = dict(raw)
    ev["id"] = str(ev.get("id") or "").strip()
    if not ev["id"] and ev.get("url"):
        ev["id"] = slug(str(ev["url"]))
    if not ev["id"]:
        return None
    cat = str(ev.get("cat") or "life")
    if cat not in VALID_CATS:
        cat = "life"
    ev["cat"] = cat
    ev["catLabel"] = str(ev.get("catLabel") or VALID_CATS[cat])
    ev["end"] = str(ev.get("end") or "")[:10]
    ev["quick"] = bool(ev.get("quick", False))
    ev["pick"] = bool(ev.get("pick", False))
    for key in ("org", "title", "benefit", "cond", "type", "url"):
        ev[key] = str(ev.get(key) or "").strip()
    if fallback_check:
        for key in REQUIRED_FIELDS:
            if key not in ("quick", "pick") and not ev.get(key):
                return None
    # 스키마에 정의된 키만, 화면 스크립트와 같은 순서로 남긴다(내부용 필드 유출 방지)
    return {key: ev[key] for key in REQUIRED_FIELDS}


def prune_expired(events: list[dict], today: date) -> tuple[list[dict], list[str]]:
    """end < today 인 이벤트를 제거하고 (남은 목록, 제거된 id 목록)을 돌려준다."""
    kept: list[dict] = []
    removed: list[str] = []
    seen: set[str] = set()
    for raw in events:
        ev = normalize_event(raw, fallback_check=False)
        if ev is None:
            print(f"[warn] id/url 이 없어 건너뜀: {str(raw)[:80]}")
            continue
        if ev["id"] in seen:
            print(f"[warn] 중복 id 건너뜀: {ev['id']}")
            continue
        due = parse_date(ev.get("end"))
        if due is None:
            print(f"[warn] 마감일 형식 오류로 유지: {ev['id']} ({ev.get('end')!r})")
        elif due < today:
            removed.append(ev["id"])
            continue
        seen.add(ev["id"])
        kept.append(ev)
    return kept, removed


def collect_new_events(today: date, existing_ids: set[str]) -> list[dict]:
    """enabled=True 인 SOURCES 에서 새 이벤트를 모은다. 실패해도 조용히 건너뛴다."""
    found: list[dict] = []
    for src in SOURCES:
        if not src.get("enabled"):
            continue
        name = src.get("name", src.get("url", "이름 없음"))
        parser = PARSERS.get(src.get("parser", "parse_rss_items"))
        if parser is None:
            print(f"[skip] {name}: 알 수 없는 parser {src.get('parser')!r}")
            continue
        try:
            raw_items = parser(fetch_text(src["url"], int(src.get("timeout", 15))), src)
        except Exception as exc:  # 사이트 차단·타임아웃·HTTP 오류 등
            print(f"[skip] {name}: {type(exc).__name__}: {exc}")
            continue
        defaults = dict(src.get("defaults") or {})
        added = 0
        for item in raw_items or []:
            merged = {**defaults, **item}
            if not merged.get("id") and merged.get("url"):
                merged["id"] = slug(f"{merged.get('org', '')}-{merged['url']}")
            ev = normalize_event(merged)
            if ev is None:
                continue
            due = parse_date(ev["end"])
            if due is None or due < today:
                continue
            if ev["id"] in existing_ids:
                continue
            found.append(ev)
            existing_ids.add(ev["id"])
            added += 1
        print(f"[source] {name}: {added}건 추가")
    return found


# ─────────────────────────────────────────────────────────────────────────────
# 메인
# ─────────────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="모찡의 혜택 보따리 — data/events.json 일일 갱신")
    ap.add_argument("--file", default=str(DATA_FILE), help="events.json 경로 (기본: data/events.json)")
    ap.add_argument("--date", help="기준일 YYYY-MM-DD (기본: Asia/Seoul 오늘)")
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 결과만 출력")
    args = ap.parse_args(argv)

    today = parse_date(args.date) if args.date else today_kst()
    if today is None:
        print(f"[error] --date 형식이 올바르지 않습니다: {args.date}", file=sys.stderr)
        return 2

    path = Path(args.file)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"[error] 파일이 없습니다: {path}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"[error] JSON 파싱 실패: {exc}", file=sys.stderr)
        return 1

    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        print("[error] events 배열이 없습니다.", file=sys.stderr)
        return 1

    kept, removed = prune_expired(events, today)
    existing_ids = {ev["id"] for ev in kept}
    new_events = collect_new_events(today, existing_ids)
    kept.extend(new_events)

    out = {"updated_at": today.isoformat(), "events": kept}
    text = json.dumps(out, ensure_ascii=False, indent=2) + "\n"

    changed = True
    if path.exists():
        changed = path.read_text(encoding="utf-8") != text
    if changed and not args.dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    print(f"[update] 기준일(KST): {today.isoformat()}")
    print(f"[update] 만료 제거: {len(removed)}건" + (f" → {', '.join(removed)}" if removed else ""))
    print(f"[update] 신규 추가: {len(new_events)}건")
    print(f"[update] 남은 혜택: {len(kept)}건")
    print(f"[update] 파일 {'변경됨' if changed else '변경 없음'}" + (" (dry-run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
