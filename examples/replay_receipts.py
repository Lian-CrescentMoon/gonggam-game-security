"""공개용으로 별도 작성한 합성 예제. 한 게임 실행에서 이미 저장한 2번 로그의 확인 응답만 유실시킨다.

본 연구는 과학기술정보통신부 및 정보통신기획평가원의 AI중심대학사업 지원을 받아 수행되었음(IITP-2026-00084)
"""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


EVENTS = [(1, "round_started"), (2, "point_earned"), (3, "round_finished")]


def receive(receiver, sequence, event):
    """한 실행에서 같은 순번과 내용이 다시 도착하면 기존 행을 유지한다."""
    with receiver:
        inserted = receiver.execute(
            "INSERT INTO records (seq, event) VALUES (?, ?) "
            "ON CONFLICT (seq) DO NOTHING",
            (sequence, event),
        ).rowcount
        stored = receiver.execute(
            "SELECT event FROM records WHERE seq = ?", (sequence,)
        ).fetchone()
        if stored != (event,):
            raise ValueError(f"순번 {sequence}의 저장 내용과 재전송 내용이 다릅니다.")
    return inserted == 1


def send_pending(sender, receiver, missing_receipts=()):
    pending = sender.execute(
        "SELECT seq, event FROM outbox WHERE confirmed = 0 ORDER BY seq"
    ).fetchall()
    outcomes = []
    for sequence, event in pending:
        inserted = receive(receiver, sequence, event)
        outcomes.append((sequence, inserted))
        # 수신 저장을 먼저 확정한 다음, 응답이 도달한 항목만 송신기에 표시한다.
        if sequence not in missing_receipts:
            with sender:
                sender.execute("UPDATE outbox SET confirmed = 1 WHERE seq = ?", (sequence,))
    return outcomes


def confirmed_through(sender):
    last = 0
    for sequence, confirmed in sender.execute("SELECT seq, confirmed FROM outbox ORDER BY seq"):
        if sequence != last + 1 or not confirmed:
            break
        last = sequence
    return last


def demonstrate(directory):
    sender_path = directory / "sender.sqlite"
    receiver_path = directory / "receiver.sqlite"
    with closing(sqlite3.connect(sender_path)) as sender, closing(sqlite3.connect(receiver_path)) as receiver:
        with sender:
            sender.execute(
                "CREATE TABLE outbox (seq INTEGER PRIMARY KEY, event TEXT NOT NULL, "
                "confirmed INTEGER NOT NULL DEFAULT 0)"
            )
            sender.executemany("INSERT INTO outbox (seq, event) VALUES (?, ?)", EVENTS)
        receiver.execute("CREATE TABLE records (seq INTEGER PRIMARY KEY, event TEXT NOT NULL)")
        initial = send_pending(sender, receiver, missing_receipts={2})
        before = confirmed_through(sender)

    # 두 저장소를 다시 열어 송신기의 디스크 기록에서 재전송 대상을 고른다.
    with closing(sqlite3.connect(sender_path)) as sender, closing(sqlite3.connect(receiver_path)) as receiver:
        replay = send_pending(sender, receiver)
        after = confirmed_through(sender)
        rows = receiver.execute("SELECT seq, event FROM records ORDER BY seq").fetchall()
        pending_again = send_pending(sender, receiver)

    if initial != [(1, True), (2, True), (3, True)] or before != 1:
        raise RuntimeError("최초 저장 결과 또는 부분 확인 위치가 다릅니다.")
    if replay != [(2, False)] or after != 3 or rows != EVENTS or pending_again:
        raise RuntimeError("재전송 대상, 확인 위치 또는 수신 기록이 예상과 다릅니다.")
    print(f"첫 응답 뒤 연속 확인 위치  {before}")
    print(f"다시 전송한 순번           {[seq for seq, _ in replay]}")
    print(f"재전송으로 추가된 수신 행  {sum(inserted for _, inserted in replay)}")
    print(f"최종 연속 확인 위치        {after}")
    print(f"최종 수신 기록 수          {len(rows)}")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        demonstrate(Path(temp))
