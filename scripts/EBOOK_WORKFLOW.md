# 전자책 샘플 추가 및 목록 자동 갱신 절차

`/ebook/` 목록 페이지(`ebook/index.html`)는 `ebook/<slug>/index.html` 폴더를 자동 스캔해 생성됩니다.
새 샘플을 추가할 때 `ebook/index.html`을 직접 수정할 필요가 없습니다.

## 1. 새 샘플 추가 방법

### 방법 A: 업로드 스크립트 사용 (권장)

```bash
# HTML + 표지 이미지 복사 → 목록 자동 갱신 → 사이트 전체 검증
./scripts/publish_ebook.sh <slug> <원본_html> [원본_cover]

# 예시
./scripts/publish_ebook.sh new-book-sample ~/drafts/sample.html ~/drafts/cover.png

# 검증 통과 시 바로 커밋까지 (푸시는 --push 추가 시에만 실행)
./scripts/publish_ebook.sh new-book-sample ~/drafts/sample.html ~/drafts/cover.png --commit
```

`<slug>`는 소문자 영문, 숫자, 하이픈(`-`)만 사용할 수 있습니다. 표지 이미지를 넘기면 확장자를 소문자로 맞춰 `ebook/<slug>/cover.<ext>`로 복사됩니다.

### 방법 B: 수동 배치 후 동기화

1. `ebook/<slug>/index.html` (및 선택적으로 `cover.png`/`cover.webp`/`cover.jpg`/`cover.jpeg`) 파일을 배치합니다.
   - 단독 페이지 공통 헤더(`/assets/nav.css`, 6개 기본 메뉴)와 GA4 태그(`G-NJL173HHPY`)가 포함되어 있어야 검증을 통과합니다.
   - 수요 검증용 샘플은 `<meta name="robots" content="noindex,nofollow">`를 유지하세요. `sitemap.xml`에서 자동으로 제외됩니다.
2. 아래 명령으로 목록을 갱신하고 검증합니다.

```bash
./scripts/publish_ebook.sh --sync
# 또는
python3 scripts/sync_ebooks.py --build
python3 scripts/sync_site.py --check
```

## 2. HTML에서 자동 추출되는 정보

`scripts/sync_ebooks.py`는 외부 패키지 없이 Python 표준 라이브러리만으로 각 샘플 HTML에서 아래 정보를 읽습니다.

- **제목**: `<h1 class="book-title">` → `<p class="book">` (+ `<p class="sample">`) → 첫 `<h1>` → `<title>` (끝의 `— 무료 샘플` 제거)
- **배지**: `<p class="eyebrow">` (없으면 `무료 샘플 공개 · 정식 출간 준비 중`)
- **설명**: `<meta name="description">` → `<p class="book-sub">` → `<p class="one-line">`
- **책 정보**: `<ul class="meta-list"><li>...</li></ul>` (예상 가격·분량·구성 등)
- **표지 이미지**: `<div class="cover-frame"><img src="..."></div>`의 상대 경로 파일, 없으면 `cover.png` / `cover.webp` / `cover.jpg` / `cover.jpeg`
- **검색 제외 여부**: `<meta name="robots">`의 `noindex` 포함 여부 (`sitemap.xml` 자동 제외 검증)

목록 카드에는 표지(있는 경우), 제목, 짧은 설명, 읽기 링크가 표시됩니다. 카드 설명은 `scripts/ebooks.json`의 수동 `description` → `<p class="book-sub">`(`reading_tip`) → 위에서 추출한 설명 순으로 선택합니다. 배지와 책 정보는 각각 `badge`, `meta`를 수동으로 지정한 경우에만 카드에 표시합니다.

아래 명령은 수동 설정을 반영한 메타데이터를 보여 줍니다. `desc`는 사이트맵에도 쓰이는 설명으로, 카드의 짧은 설명과 다를 수 있습니다.

```bash
python3 scripts/sync_ebooks.py --list
```

## 3. 순서 고정·문구 오버라이드·숨김 (`scripts/ebooks.json`)

새 폴더는 `scripts/ebooks.json`에 등록하지 않아도 **자동으로 목록 맨 위(slug 알파벳순)**에 추가됩니다.
순서를 고정하거나 문구를 덮어쓰고 싶을 때만 `scripts/ebooks.json`에 항목을 추가하세요.

```json
{
  "ebooks": [
    {
      "slug": "my-sample",
      "badge": "무료 샘플 공개",
      "title": "표시 제목 덮어쓰기",
      "description": "설명 문구 덮어쓰기",
      "meta": ["예상 가격 3,900원", "예상 분량 40쪽"],
      "cta": "샘플 보기",
      "hidden": false
    }
  ]
}
```

- `hidden: true`로 설정하면 폴더는 유지하면서 `/ebook/` 목록에서만 숨길 수 있습니다.
- `scripts/ebooks.json`에 적은 `slug`의 `ebook/<slug>/index.html`이 없으면 검증 단계에서 `[EBOOK-CONFIG]` 오류가 발생합니다.

## 4. `pre-commit` 훅 자동 갱신

`scripts/hooks/pre-commit` 훅은 커밋 대상에 `ebook/` 또는 `scripts/ebooks.json`, `scripts/sync_ebooks.py`, `scripts/sync_site.py`가 포함될 때 다음 작업을 자동 실행합니다.

1. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/sync_ebooks.py --build` 실행
2. `ebook/index.html`이 바뀌었다면 자동으로 `git add ebook/index.html`
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/sync_site.py --check` 실행 (오류 시 커밋 중단)

신규 클론한 저장소에서는 한 번만 훅 경로를 활성화하세요.

```bash
git config core.hooksPath scripts/hooks
```

> 참고: `hatch-git`처럼 보안상 `core.hooksPath` 설정이 제한된 환경에서는 위 훅이 자동 실행되지 않으므로, 커밋 전에 `./scripts/publish_ebook.sh` (또는 `python3 scripts/sync_ebooks.py --build && python3 scripts/sync_site.py --check`)를 직접 실행하세요.

## 5. 검증 명령

```bash
python3 scripts/sync_ebooks.py --check   # ebook/index.html 동기화·표지·설정 검증
python3 scripts/sync_site.py --check     # 사이트 전체 링크·GA4·네비·sitemap·ebook 검증
```

> 참고: 저장소에 `scripts/__pycache__/sync_site.cpython-312.pyc`가 추적되어 있으므로 수동 실행 시 `PYTHONDONTWRITEBYTECODE=1` 또는 `python3 -B`를 붙이면 불필요한 `.pyc` 변경을 피할 수 있습니다.
