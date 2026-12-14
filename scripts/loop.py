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


def newer_code() -> bool:
    """main 에 새 커밋이 올라왔는지(올라왔으면 하던 일 끝낸 뒤 물러나 새 코드 실행에 자리를 넘김)."""
    repo, sha, ref = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_SHA"), os.environ.get("GITHUB_REF_NAME", "main")
    if not (repo and sha):
        return False
    try:
        import requests
        h = {"Accept": "application/vnd.github.sha"}
        if os.environ.get("GH_TOKEN"):
            h["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
        r = requests.get(f"https://api.github.com/repos/{repo}/commits/{ref}", headers=h, timeout=15)
        return r.ok and r.text.strip() != sha
    except Exception:
        return False


def main():
    end = time.time() + RUN_MINUTES * 60
    print(f"대기 시작 ({RUN_MINUTES:.0f}분)", flush=True)
    last_check = 0.0
    while time.time() < end:
        if time.time() - last_check > 120:
            last_check = time.time()
            if newer_code():
                print("새 코드가 올라옴 → 하던 일 없음, 새 실행에 자리 넘김", flush=True)
                out = os.environ.get("GITHUB_OUTPUT")
                if out:
                    with open(out, "a") as f:
                        f.write("newcode=true\n")
                return
        try:
            # 새 메시지가 올 때까지 최대 50초 기다림 (확인만, 지우지 않음)
            if not tg.get_updates(wait=50):
                continue
            time.sleep(4)  # "한장짜리로" + 전달 글처럼 연달아 보낸 메시지를 한 번에 받도록 잠깐 기다림
            if newer_code():  # 새 코드가 이미 올라와 있으면 메시지는 그대로 두고(확인 안 함) 새 실행에 넘김
                print("새 코드가 올라옴 → 이 메시지는 새 실행이 처리", flush=True)
                out = os.environ.get("GITHUB_OUTPUT")
                if out:
                    with open(out, "a") as f:
                        f.write("newcode=true\n")
                return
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
