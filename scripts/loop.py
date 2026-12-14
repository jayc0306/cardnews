"""상시 대기: 텔레그램 메시지를 기다렸다가(롱폴링) 오면 바로 처리한다.

GitHub Actions 한 번 실행은 최대 6시간이라, RUN_MINUTES 가 지나면 끝내고
워크플로가 스스로 다음 실행을 이어 붙인다(.github/workflows/cardnews.yml 마지막 단계).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import poll  # noqa: E402
import tg  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_MINUTES = float(os.environ.get("RUN_MINUTES", "330"))


def main():
    end = time.time() + RUN_MINUTES * 60
    print(f"대기 시작 ({RUN_MINUTES:.0f}분)", flush=True)
    while time.time() < end:
        try:
            # 새 메시지가 올 때까지 최대 50초 기다림 (확인만, 지우지 않음)
            if not tg.get_updates(wait=50):
                continue
            time.sleep(4)  # "한장짜리로" + 전달 글처럼 연달아 보낸 메시지를 한 번에 받도록 잠깐 기다림
            ready = poll.main() or 0
            if ready:
                print(f"작업 {ready}개 처리 시작", flush=True)
                subprocess.run(["bash", os.path.join(ROOT, "scripts", "run_jobs.sh")], cwd=ROOT, timeout=50 * 60)
        except Exception:
            traceback.print_exc()
            time.sleep(15)
    print("시간 종료 → 다음 실행으로 넘김", flush=True)


if __name__ == "__main__":
    main()
