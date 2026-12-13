"""기사 → 카드뉴스 원고(JSON). Claude API 사용."""
from __future__ import annotations

import base64
import io
import json

import anthropic
from PIL import Image

MODEL = "claude-opus-5-5"

STYLE_GUIDE = {
    "story": """[스타일: 스토리텔링형 (흰 배경 카드)]
- 문체: 음슴체(~했음, ~였음, ~음). 짧은 사실 문장. 감정어·형용사 최소화, 사실 자체로 때린다.
- 구성(8~10장 권장): 표지 훅 → 인물/대상 소개(사람 냄새 나는 디테일) → 사건 경위(시간·장소 구체적으로)
  → 결과/피해 → 사건이 커지는 지점 → 과거 유사 사례/역사(연도로 시작) → 통계(숫자 비교) → 독자와의 연결
  ("한국 사람/한국 투자자에게도 ~") → 여운·반응으로 마무리(마지막 장 bg=gray).
- headline: 2줄(\\n), 첫 줄은 상황/시간, 둘째 줄은 핵심을 [[빨강]]으로. 예: "11월 25일 밤 9시 20분,\\n재키 량은 D선 지하철로 퇴근했음."
- fact: 1~2줄, 전체를 __밑줄__로 감싼 핵심 사실.
- body: 1~2줄, 중요한 단어만 **굵게**.
- punch: 1~2줄 빨간 결론. 핵심어는 __밑줄__ 가능. 장마다 한 방이 있어야 함.
- labels: 사진 위 작은 라벨 0~3개(연도, 장소, 수치 등 6~12자). pos는 tl,tr,bl,br,ml,mr 중 택1.
- 수치 비교가 핵심인 장은 stat을 채운다(before/after). 아니면 stat 값은 모두 빈 문자열.
- kicker는 빈 문자열.""",
    "photo": """[스타일: 포토 브리핑형 (풀사진 다크 카드)]
- 문체: 신문 평서체(~했다, ~이다). 차분하고 단정하게.
- 구성(8~12장 권장): 표지(이슈 정리) → 핵심 사건 → 배경/원인 → 각 주체 입장(인물별 1장) → 외부 시각/반응
  → 쟁점 → 전망("~할 수 있다")으로 마무리.
- cover_headline: 2줄, 핵심 키워드 하나만 [[ ]]로 감싼다(빨간 하이라이트 박스). 예: "UN도 우려한 [[삼권분립]] 붕괴\\n조희대 탄핵 이슈 정리"
- kicker: 헤드라인 위 작은 회색 한 줄(인물 직함·이름, 또는 맥락 한 줄). 없으면 빈 문자열.
- headline: 한 줄 18자 이내, 명사형/짧은 구 (예: "판결과 탄핵 사이, 단 하루"). 마크업 없이.
- fact, body: 각각 2줄짜리 문단(\\n으로 줄 나눔). 날짜·숫자·주체를 앞에. 중요한 구절만 **굵게**.
- punch: 대부분 빈 문자열. 인용문이 있으면 punch에 “따옴표” 인용.
- labels는 빈 배열, stat 값은 모두 빈 문자열, bg는 white.""",
}

SYSTEM = """너는 인스타그램 카드뉴스 전문 에디터다. 주어진 기사만 근거로 캐러셀 원고를 만든다.

원칙
- 기사에 없는 사실·숫자·인용을 만들지 않는다. 불확실하면 쓰지 않는다.
- 슬라이드 한 장 = 메시지 하나. 한 줄은 22자 안팎, 줄바꿈은 \\n 으로 직접 지정한다.
- 표지는 스크롤을 멈추게 하는 훅: 가장 충격적이거나 궁금한 지점 하나를 2줄로.
- 마크업: **굵게**  [[빨강/하이라이트]]  __밑줄__
- 이미지: 첨부된 이미지는 0번부터 번호가 붙어 있다. 각 장에 가장 맞는 이미지 번호를 image_index로 고른다.
  같은 이미지를 반복해도 되지만 가능하면 다양하게. 맞는 게 없거나 이미지가 없으면 -1.
  얼굴이 크게 나온 사진은 표지에 우선.
- caption: 인스타 본문. 첫 줄에 [제목 한 줄], 이어서 3~6문단으로 맥락과 에디터의 관점을 담되 사실과 의견을 구분한다.
  마지막에 출처(매체명) 한 줄. 해시태그는 caption에 넣지 말고 hashtags에 10~15개(# 없이).
- reel_hook: 릴스 첫 화면용 아주 짧은 문장(12자 이내)."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["cover_headline", "cover_kicker", "cover_image_index", "slides", "caption", "hashtags", "reel_hook"],
    "properties": {
        "cover_headline": {"type": "string"},
        "cover_kicker": {"type": "string"},
        "cover_image_index": {"type": "integer"},
        "reel_hook": {"type": "string"},
        "caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "slides": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kicker", "headline", "image_index", "labels", "fact", "body", "punch", "stat", "bg"],
                "properties": {
                    "kicker": {"type": "string"},
                    "headline": {"type": "string"},
                    "image_index": {"type": "integer"},
                    "labels": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["text", "pos"],
                            "properties": {
                                "text": {"type": "string"},
                                "pos": {"type": "string", "enum": ["tl", "tr", "bl", "br", "ml", "mr"]},
                            },
                        },
                    },
                    "fact": {"type": "string"},
                    "body": {"type": "string"},
                    "punch": {"type": "string"},
                    "stat": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["title", "before_value", "before_label", "after_value", "after_label"],
                        "properties": {k: {"type": "string"} for k in
                                       ["title", "before_value", "before_label", "after_value", "after_label"]},
                    },
                    "bg": {"type": "string", "enum": ["white", "gray"]},
                },
            },
        },
    },
}


def _image_block(im: Image.Image) -> dict:
    im = im.copy()
    im.thumbnail((1024, 1024))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode()}}


def write_story(article: dict, style: str = "story", slides: int | None = None,
                extra_note: str = "", source_name: str = "") -> dict:
    client = anthropic.Anthropic()
    content: list[dict] = []
    for i, im in enumerate(article.get("images", [])):
        content.append({"type": "text", "text": f"[이미지 {i}]"})
        content.append(_image_block(im))
    n = f"본문 슬라이드는 {slides}장(표지 제외)." if slides else "본문 슬라이드 수는 내용에 맞게(표지 제외 7~11장)."
    content.append({"type": "text", "text": (
        f"{STYLE_GUIDE[style]}\n\n{n}\n"
        + (f"출처 매체명: {source_name}\n" if source_name else "")
        + (f"추가 요청: {extra_note}\n" if extra_note else "")
        + f"\n<article>\n제목: {article.get('title', '')}\nURL: {article.get('url', '')}\n\n{article['body']}\n</article>"
    )})

    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=32000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": content}],
    ) as stream:
        msg = stream.get_final_message()

    if msg.stop_reason == "refusal":
        raise RuntimeError("모델이 이 기사의 원고 작성을 거절했습니다. 다른 기사로 시도해 주세요.")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("원고가 너무 길어 잘렸습니다. 슬라이드 수를 줄여 다시 시도해 주세요.")
    text = next(b.text for b in msg.content if b.type == "text")
    return json.loads(text)
