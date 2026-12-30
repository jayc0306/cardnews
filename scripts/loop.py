"""상시 대기: 텔레그램 메시지를 기다렸다가(롱폴링) 오면 바로 처리한다.

GitHub Actions 한 번 실행은 최대 6시간이라, RUN_MINUTES 가 지나면 끝내고
워크플로가 스스로 다음 실행을 이어 붙인다(.github/workflows/cardnews.yml 마지막 단계).
"""
from __future__ import annotations

import os
import subprocess
import signal
import shutil
import json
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


JOB_LIMIT = 30 * 60  # 작업 한 묶음 최대 30분


def _alarm(*_):
    raise TimeoutError("시간 초과")


signal.signal(signal.SIGALRM, _alarm)


def run_jobs():
    """작업 처리. 30분 넘게 걸리면 통째로 끄고, 남은 작업은 알린 뒤 지운다(같은 작업이 계속 다시 돌며 봇을 막지 않게)."""
    p = subprocess.Popen(["bash", os.path.join(ROOT, "scripts", "run_jobs.sh")], cwd=ROOT, start_new_session=True)
    try:
        p.wait(timeout=JOB_LIMIT)
    except subprocess.TimeoutExpired:
        print("작업 시간 초과 → 강제 종료", flush=True)
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            pass
        p.wait()
    work = os.path.join(ROOT, "work")
    for name in os.listdir(work) if os.path.isdir(work) else []:
        d = os.path.join(work, name)
        try:
            with open(os.path.join(d, "job.json"), encoding="utf-8") as f:
                chat = json.load(f)["chat_id"]
            tg.send_message(chat, "이 작업은 처리하다 멈췄어요(시간 초과). 링크나 글을 다시 보내 주세요.")
        except Exception:
            pass
        shutil.rmtree(d, ignore_errors=True)


def main():
    end = time.time() + RUN_MINUTES * 60
    print(f"대기 시작 ({RUN_MINUTES:.0f}분)", flush=True)
    last_check = 0.0
    fails = 0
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
            signal.alarm(15 * 60)  # 링크 읽기·영상 받기가 멈추면 15분 뒤 포기 (봇 전체가 멈추지 않게)
            try:
                ready = poll.main() or 0
            finally:
                signal.alarm(0)
            if ready:
                print(f"작업 {ready}개 처리 시작", flush=True)
                run_jobs()
        except Exception as e:
            traceback.print_exc()
            fails += 1
            if fails >= 2:  # 같은 메시지에서 계속 오류 → 그 메시지를 건너뛰고 알림 (봇이 막히지 않게)
                try:
                    ups = tg.get_updates(wait=0)
                    if ups:
                        tg.ack(ups[-1]["update_id"])
                        for c in {(u.get("message") or {}).get("chat", {}).get("id") for u in ups} - {None}:
                            if not poll.ALLOWED or c in poll.ALLOWED:
                                tg.send_message(c, f"메시지를 처리하다 오류가 나서 건너뛰었어요. 다시 보내 주세요.\n({type(e).__name__}: {str(e)[:200]})")
                except Exception:
                    traceback.print_exc()
                fails = 0
            time.sleep(15)
            continue
        fails = 0
    print("시간 종료 → 다음 실행으로 넘김", flush=True)


if __name__ == "__main__":
    main()
