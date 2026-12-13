# 인스타 카드뉴스·릴스 자동 제작 (텔레그램 + GitHub Actions, 무료)

텔레그램 봇에 기사 링크 → 10~30분 뒤 카드뉴스 PNG + 릴스 MP4 + 캡션·해시태그가 텔레그램으로 옴 → 직접 업로드.
PC를 꺼 놔도 GitHub에서 돌아가고, 원고는 Claude 구독으로 써서 API 요금이 없다.

## 흐름
1. `scripts/poll.py` — 5분마다 텔레그램 확인, 기사 본문·사진 수집 → `work/<id>/`
2. Claude Code (구독 토큰) — `prompts/write_story.md` 규칙대로 `story.json` 원고 작성
3. `scripts/finish.py` — 카드·릴스 렌더 → 텔레그램 전송

## 스타일 2종
| 스타일 | 레퍼런스 | 판형 | 특징 |
|---|---|---|---|
| `story` | dy1.mag | 1080×1440 | 흰 배경, 헤드라인 핵심 빨강, 사진+라벨, 밑줄 사실 → 굵은 키워드 → 빨간 결론, 음슴체 |
| `photo` | THE MOVE | 1080×1350 | 풀사진+하단 어둠, 회색 킥커, 형광 헤드라인, 흰 2줄 문단 2개, 평서체, 필름 그레인 |

글꼴: Pretendard (`fonts/`, OFL 라이선스). 레이아웃 수치는 `cardnews/render.py` 맨 위 주석 참고.

## 처음 한 번 설정
1. **텔레그램 봇**: @BotFather → `/newbot` → 봇 토큰 받기
2. **구독 토큰**: PC 터미널에서 `claude setup-token` → 나온 토큰 복사 (Pro/Max 구독 필요)
3. **GitHub 공개 저장소** 만들고 이 폴더 전체 올리기
4. 저장소 → Settings → Secrets and variables → Actions
   - **Secrets** (비밀값, 공개 저장소여도 안 보임)
     - `TELEGRAM_BOT_TOKEN` = 1번 토큰
     - `CLAUDE_CODE_OAUTH_TOKEN` = 2번 토큰
     - `ALLOWED_CHAT_IDS` = 내 채팅 ID (5번에서 확인)
   - **Variables**
     - `BRAND_NAME` (예: BLOCKMEDIA), `DEFAULT_STYLE` (story / photo)
     - 선택: `BRAND_TAGLINE`, `BRAND_TAGLINE_SUB` (photo 스타일 마지막 장)
5. 봇에 `/start` 보내고 → Actions 탭 → cardnews → Run workflow → 봇이 채팅 ID를 답장 → `ALLOWED_CHAT_IDS` 에 저장
   (ALLOWED_CHAT_IDS 를 넣기 전에는 누구 메시지든 처리하니 꼭 넣을 것)

## 텔레그램 사용법
- 링크만 → 기본 스타일 / `/story 링크` / `/photo 링크`
- 텔레그램 공개 채널 글 링크(`https://t.me/채널/번호`)도 됨 → 글·사진을 가져오고, 글 안의 기사 링크도 따라가 합침
- 다른 채널 글을 봇에게 **전달(포워드)** 해도 됨 (사진 앨범 포함). 스타일을 바꾸려면 전달 직후 `/photo` 만 보내기
- 비공개 채널 링크(`t.me/c/...`)는 못 읽으니 전달로 보낼 것
- 링크 뒤에 요청: `/photo 링크 8장으로, 투자자 관점 강조`
- 사진을 직접 쓰려면: 사진을 보내면서 **캡션에 링크** (앨범도 가능)
- 링크가 막힌 기사: 본문을 통째로 붙여 보내기

## 알아둘 점
- GitHub 예약 실행은 5분 간격이 원칙이지만 실제로는 지연이 잦다 (보통 10~30분).
- 저장소에 60일 동안 커밋이 없으면 GitHub가 예약 실행을 멈춘다 → Actions 탭에서 다시 켜기.
- 원고 작성은 구독 사용량에서 차감된다.
- 공개 저장소라 실행 로그(원고 내용 일부)는 누구나 볼 수 있다. 토큰은 Secrets 라 안 보인다.

## PC에서 직접 돌리기 (선택)
- `python make.py --rerender <폴더> --style photo` : story.json 고친 뒤 다시 그리기
- `bot.py`, `cardnews/writer.py` : Claude API 키를 쓰는 즉시 응답형 (유료, 기본은 안 씀)
