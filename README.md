# 🎁 모찡의 혜택 보따리

은행·카드·통신사·생활/편의 혜택을 **모찡**이 한 보따리에 챙겨 주는 공개 안내 페이지입니다.

- **라이브 주소:** https://hancum12.github.io/mojjing-benefits/
- **저장소:** https://github.com/hancum12/mojjing-benefits

## 무엇을 하는 서비스인가요?

- 오늘 마감이 임박한 혜택(`D-3`), 은행·카드·통신사·생활·편의별 혜택을 **가로 스와이프 선반**으로 보여 줍니다.
- 카드를 누르면 상세 **바텀시트**가 열리고 `찜 ★`, `도장 쾅!`, `참여하기 →`(공식 페이지 새 탭)로 이어집니다.
- `홈 / 찜함 / 챙김` 상태는 브라우저 `localStorage`에만 저장됩니다(서버·로그인 없음).
- D-day는 `Asia/Seoul` 기준으로 브라우저에서 직접 계산하며, 마감된 혜택(`D-day < 0`)은 화면에 나오지 않습니다.

## 폴더 구조

```
mojjing-benefits/
├── index.html                      # 앱 화면 (정적 HTML/CSS/JS 1개 파일)
├── mojjing_hero.png                # 마스코트 모찡 이미지
├── data/
│   └── events.json                 # 혜택 데이터 (updated_at + events[])
├── scripts/
│   └── update_events.py            # 만료 정리·자동 갱신 스크립트 (표준 라이브러리만)
├── .github/workflows/
│   └── daily-update.yml            # 매일 06:00 KST 자동 실행
├── .nojekyll                       # GitHub Pages Jekyll 처리 생략
└── README.md
```

## 설계 원칙

1. **로그인·스크래핑 없음** — 누구나 로그인 없이 볼 수 있는 공개 페이지/RSS만 소스로 쓴다. API 키도 필요 없다.
2. **요약 + 공식 링크만** — 이 페이지는 혜택을 요약해 보여 주고, 실제 응모·결제는 각 공식 앱/웹에서 사용자가 직접 한다. 비밀번호·계정 정보를 받지 않는다.
3. **실패해도 안전** — `data/events.json`을 못 불러오면 `index.html`에 내장된 같은 목록으로 동작한다. 자동 수집 소스가 막히거나 형식이 바뀌어도 스크립트는 경고만 남기고 나머지를 그대로 저장한다.
4. **조용한 갱신** — 자동 워크플로는 `data/events.json`이 실제로 바뀐 날에만 커밋한다.

## 혜택 추가하기 (수동)

`data/events.json`의 `events` 배열에 아래 형식으로 한 건을 추가하면 됩니다.

| 필드 | 설명 |
| --- | --- |
| `id` | 고유 ID (영문 소문자·하이픈, 예: `hana-yearend-draw`) |
| `cat` | `bank` · `card` · `tel` · `life` 중 하나 |
| `catLabel` | 화면 배지 글자 (예: `은행`) |
| `org` | 기관명 (예: `하나은행`) |
| `title` | 혜택 제목 |
| `benefit` | 혜택 한 줄 요약 |
| `cond` | 참여 조건·기간 메모 |
| `end` | 마감일 `YYYY-MM-DD` (지나면 자동 제외) |
| `type` | 혜택 유형 (예: `즉시할인`, `추첨`) |
| `quick` | 1분 컷 이벤트 여부 (`true`/`false`) |
| `pick` | 맨 위 `모찡이 뽑은 오늘의 PICK` 카드 노출 여부 |
| `url` | 공식 안내 링크 (`https://`) |

`updated_at`은 마지막 갱신일(KST, `YYYY-MM-DD`)입니다.

## 자동 갱신 소스 추가하기

1. `scripts/update_events.py`의 `SOURCES`에 공개 소스를 하나 추가합니다. (`enabled`는 준비가 끝날 때 `True`로)
2. RSS/Atom이면 기본 `parse_rss_items`를 그대로 쓰고 `defaults`에 `cat`, `catLabel`, `org`, `type` 등을 채웁니다.
3. 사이트 구조가 다르면 `PARSERS`에 파서 함수를 추가해 `SOURCES`의 `parser`에서 이름으로 고릅니다.

```python
SOURCES = [
    {
        "name": "○○은행 공개 이벤트 RSS",
        "url": "https://example.com/events.rss",
        "parser": "parse_rss_items",
        "enabled": True,
        "defaults": {
            "cat": "bank", "catLabel": "은행", "org": "○○은행",
            "type": "응모·추첨", "quick": False, "pick": False,
            "benefit": "", "cond": "공식 안내 확인",
        },
    },
]
```

소스가 응답하지 않거나 형식이 깨져도 해당 소스만 건너뛰고 나머지는 정상 저장됩니다.

## 자동화 (GitHub Actions)

- `.github/workflows/daily-update.yml`
- 실행 시각: 매일 **06:00 KST** (`cron: "0 21 * * *"` UTC) + 수동 실행(`workflow_dispatch`)
- 하는 일: `python3 scripts/update_events.py` → 만료 혜택 제거, `updated_at` 갱신 → `data/events.json`이 바뀐 경우에만 커밋·푸시
- 권한: `contents: write` (GitHub Actions 기본 토큰)

## 로컬에서 확인하기

```bash
cd mojjing-benefits
python3 -m http.server 8000        # http://localhost:8000
python3 scripts/update_events.py --dry-run        # 만료 정리 결과 미리보기
python3 scripts/update_events.py --date 2026-12-31 --dry-run
python3 -m py_compile scripts/update_events.py    # 문법 검사
```

> `index.html`은 `data/events.json`을 `fetch`로 읽기 때문에 `file://`이 아닌 로컬 서버로 여는 것을 권장합니다. (`file://`로 열어도 내장 목록으로 동작합니다.)
