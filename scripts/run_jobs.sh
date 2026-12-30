#!/usr/bin/env bash
# work/ 에 준비된 작업들을 끝까지 처리: 장면 목록 → 원고 → 사진 검색·선택 → 렌더·전송
set -u
cd "$(dirname "$0")/.."

timeout 600 python scripts/prep_video.py || true

timeout 1080 claude -p "$(cat prompts/write_story.md)" \
  --permission-mode acceptEdits \
  --allowedTools "Read,Glob,Write,Edit,WebSearch,WebFetch" \
  --disallowedTools "Bash" \
  --max-turns 100 2>&1 | tee work/_write.log; rc=${PIPESTATUS[0]}
[ "$rc" = 0 ] || echo "원고 작성 단계 오류 (코드 $rc)" | tee -a work/_write.log

timeout 720 claude -p "$(cat prompts/search_images.md)" \
  --permission-mode acceptEdits \
  --allowedTools "Read,Glob,Write,WebSearch,WebFetch" \
  --disallowedTools "Bash,Edit" \
  --max-turns 120 || echo "사진 웹 검색 단계 오류(계속 진행)"

timeout 300 python scripts/find_images.py || true

if ls work/*/candidates.json >/dev/null 2>&1; then
  timeout 480 claude -p "$(cat prompts/pick_images.md)" \
    --permission-mode acceptEdits \
    --allowedTools "Read,Glob,Write" \
    --disallowedTools "Bash,Edit,WebFetch,WebSearch" \
    --max-turns 80 || echo "사진 고르기 단계 오류(계속 진행)"
fi

python scripts/finish.py
