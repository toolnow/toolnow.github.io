#!/usr/bin/env bash
set -euo pipefail

export PYTHONDONTWRITEBYTECODE=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

usage() {
  cat <<'EOF'
Usage:
  ./scripts/publish_ebook.sh --sync
      기존 ebook/<slug>/ 폴더를 자동 스캔해 ebook/index.html을 갱신하고 전체 검증을 수행합니다.

  ./scripts/publish_ebook.sh <slug> <source_html> [source_cover] [--commit] [--push]
      새 전자책 샘플 HTML(및 선택적 표지 이미지)을 ebook/<slug>/ 에 복사한 뒤
      목록 자동 갱신 및 검증을 실행합니다.

Options:
  --sync      복사 없이 목록 갱신 + 검증만 실행 (인자 없을 때 기본 동작)
  --commit    검증 통과 시 ebook/<slug>/, ebook/index.html (및 변경된 scripts/ebooks.json) 커밋
  --push      --commit 과 함께 사용 시 origin 현재 브랜치로 푸시
  -h, --help  도움말 출력

Examples:
  ./scripts/publish_ebook.sh my-book-sample ~/drafts/sample.html ~/drafts/cover.png
  ./scripts/publish_ebook.sh my-book-sample ~/drafts/sample.html ~/drafts/cover.png --commit
  ./scripts/publish_ebook.sh --sync
EOF
}

DO_SYNC=0
DO_COMMIT=0
DO_PUSH=0
POSITIONAL=()

for arg in "$@"; do
  case "$arg" in
    -h|--help)
      usage
      exit 0
      ;;
    --sync)
      DO_SYNC=1
      ;;
    --commit)
      DO_COMMIT=1
      ;;
    --push)
      DO_PUSH=1
      ;;
    --*)
      echo "Error: 알 수 없는 옵션입니다: $arg" >&2
      usage >&2
      exit 1
      ;;
    *)
      POSITIONAL+=("$arg")
      ;;
  esac
done

if [[ "$DO_PUSH" -eq 1 && "$DO_COMMIT" -eq 0 ]]; then
  echo "Error: --push 는 --commit 과 함께 사용해야 합니다." >&2
  exit 1
fi

cd "$REPO_ROOT"

if [[ ${#POSITIONAL[@]} -eq 0 ]]; then
  DO_SYNC=1
fi

SLUG=""
if [[ "$DO_SYNC" -eq 0 ]]; then
  if [[ ${#POSITIONAL[@]} -lt 2 || ${#POSITIONAL[@]} -gt 3 ]]; then
    echo "Error: 인자는 <slug> <source_html> [source_cover] 형식이어야 합니다." >&2
    usage >&2
    exit 1
  fi

  SLUG="${POSITIONAL[0]}"
  SOURCE_HTML="${POSITIONAL[1]}"
  SOURCE_COVER="${POSITIONAL[2]:-}"

  if [[ ! "$SLUG" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
    echo "Error: slug는 소문자 영문/숫자/하이픈만 허용됩니다: $SLUG" >&2
    exit 1
  fi

  if [[ ! -f "$SOURCE_HTML" ]]; then
    echo "Error: HTML 파일을 찾을 수 없습니다: $SOURCE_HTML" >&2
    exit 1
  fi

  if [[ -n "$SOURCE_COVER" && ! -f "$SOURCE_COVER" ]]; then
    echo "Error: 표지 이미지 파일을 찾을 수 없습니다: $SOURCE_COVER" >&2
    exit 1
  fi

  TARGET_DIR="${REPO_ROOT}/ebook/${SLUG}"
  mkdir -p "$TARGET_DIR"
  cp "$SOURCE_HTML" "${TARGET_DIR}/index.html"
  echo "[publish_ebook] Copied HTML -> ebook/${SLUG}/index.html"

  if [[ -n "$SOURCE_COVER" ]]; then
    ext="${SOURCE_COVER##*.}"
    ext="$(printf '%s' "$ext" | tr '[:upper:]' '[:lower:]')"
    if [[ -z "$ext" || "$ext" == "$SOURCE_COVER" ]]; then
      echo "Error: 표지 이미지 파일 확장자를 확인할 수 없습니다: $SOURCE_COVER" >&2
      exit 1
    fi
    cp "$SOURCE_COVER" "${TARGET_DIR}/cover.${ext}"
    echo "[publish_ebook] Copied cover -> ebook/${SLUG}/cover.${ext}"
  fi
fi

echo "[publish_ebook] Running sync_site.py --build ..."
python3 scripts/sync_site.py --build

echo "[publish_ebook] Running sync_site.py --check ..."
python3 scripts/sync_site.py --check

if [[ "$DO_COMMIT" -eq 1 ]]; then
  STAGE_PATHS=("ebook/index.html")
  if [[ -n "$SLUG" ]]; then
    STAGE_PATHS+=("ebook/${SLUG}/")
  fi
  if ! git diff --quiet -- scripts/ebooks.json || [[ -n "$(git ls-files --others --exclude-standard -- scripts/ebooks.json)" ]]; then
    STAGE_PATHS+=("scripts/ebooks.json")
  fi
  git add "${STAGE_PATHS[@]}"
  if [[ -n "$SLUG" ]]; then
    COMMIT_MSG="Add ebook sample: ${SLUG}"
  else
    COMMIT_MSG="Sync ebook listing"
  fi
  git commit -m "$COMMIT_MSG"
  if [[ "$DO_PUSH" -eq 1 ]]; then
    git push origin HEAD
  fi
else
  echo ""
  echo "[publish_ebook] 현재 변경 상태:"
  git status -s ebook/ scripts/
  echo ""
  echo "[publish_ebook] 커밋·푸시 예시:"
  if [[ -n "$SLUG" ]]; then
    echo "  git add ebook/${SLUG}/ ebook/index.html"
    echo "  git commit -m \"Add ebook sample: ${SLUG}\""
  else
    echo "  git add ebook/index.html"
    echo "  git commit -m \"Sync ebook listing\""
  fi
  echo "  git push origin main"
fi
