#!/usr/bin/env python3
"""네트워크 경량화 측정: 토픽별 대역폭·주기, 인터페이스 전체 트래픽, 장비별 ping을 한 번에 잰다.

  python3 tools/net_measure.py -l play_pc2 --no-ros            # 바로 시작, Ctrl+C로 멈추면 저장
  python3 tools/net_measure.py -l baseline -d 60              # 60초, 보이는 토픽 전부
  python3 tools/net_measure.py -l jpeg60 -d 30 --hosts 192.168.107.101 192.168.107.102
  python3 tools/net_measure.py -l raw --topics /robot2/oakd/rgb/image_raw/compressed /robot2/tf
  python3 tools/net_measure.py -l real_pc1 --no-ros --at 11:30:00  # 여러 PC가 같은 시각에 시작
  python3 tools/net_measure.py --compare                      # 지금까지 잰 라벨끼리 비교

-d가 없으면 Ctrl+C까지 잰다. -d가 있어도 Ctrl+C로 일찍 멈출 수 있고, 멈춘 시점까지의 결과를 저장한다.
결과는 backend/net_results/ 에 쌓인다 (--out으로 바꿀 수 있다).
  summary.csv            측정 1회당 1줄 (라벨별 비교용)
  <시각>_<라벨>_topics.csv 토픽별 KB/s·Hz·메시지 크기·주기 지터

주의: 토픽을 구독하면 원래 이 PC로 안 오던 데이터도 오게 된다. 그래서 토픽 측정 중의
인터페이스 트래픽은 실제보다 클 수 있다. 실제 총량은 게임 서버만 켜 둔 채 --no-ros로 잰다.
"""
import argparse
import csv
import json
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BACKEND_DIR / "net_results"
SKIP_TOPICS = {"/rosout", "/parameter_events"}
SUMMARY_FIELDS = ["time", "label", "duration_s", "iface", "rx_kbps", "tx_kbps", "rx_peak_kbps", "tx_peak_kbps",
                  "topics", "topic_total_kbps", "ping"]


def default_iface() -> str:
    """기본 경로가 나가는 인터페이스 (예: eno1)."""
    out = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True).stdout
    m = re.search(r"\bdev (\S+)", out)
    return m.group(1) if m else "eno1"


def read_iface(iface: str) -> tuple[int, int]:
    for line in Path("/proc/net/dev").read_text().splitlines():
        name, _, rest = line.partition(":")
        if name.strip() == iface:
            f = rest.split()
            return int(f[0]), int(f[8])  # rx_bytes, tx_bytes
    sys.exit(f"인터페이스 없음: {iface}")


class IfaceSampler(threading.Thread):
    """1초마다 rx/tx 바이트를 읽어 평균과 최대 초당 트래픽을 구한다."""

    def __init__(self, iface: str):
        super().__init__(daemon=True)
        self.iface = iface
        self.rates: list[tuple[float, float]] = []
        self.stop = threading.Event()

    def run(self):
        self.t0, (self.rx0, self.tx0) = time.monotonic(), read_iface(self.iface)
        prev_t, prev = self.t0, (self.rx0, self.tx0)
        while not self.stop.wait(1.0):
            t, cur = time.monotonic(), read_iface(self.iface)
            dt = t - prev_t
            self.rates.append(((cur[0] - prev[0]) / dt / 1024, (cur[1] - prev[1]) / dt / 1024))
            prev_t, prev = t, cur
        self.t1, (self.rx1, self.tx1) = time.monotonic(), read_iface(self.iface)

    def result(self) -> dict:
        dt = self.t1 - self.t0
        return {
            "rx_kbps": (self.rx1 - self.rx0) / dt / 1024,
            "tx_kbps": (self.tx1 - self.tx0) / dt / 1024,
            "rx_peak_kbps": max((r for r, _ in self.rates), default=0.0),
            "tx_peak_kbps": max((t for _, t in self.rates), default=0.0),
        }


def start_ping(host: str) -> subprocess.Popen:
    # 따로 세션을 둬서 터미널 Ctrl+C가 ping에 직접 가지 않게 한다. 끝낼 때 SIGINT를 보내 요약을 받는다
    return subprocess.Popen(["ping", "-i", "0.2", "-W", "1", host], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)


def stop_ping(p: subprocess.Popen) -> dict:
    p.send_signal(signal.SIGINT)
    return parse_ping(p.communicate()[0])


def wait_stop(end: float | None, step=None) -> bool:
    """end(monotonic)까지 또는 Ctrl+C까지 기다린다. Ctrl+C면 True."""
    try:
        while end is None or time.monotonic() < end:
            step() if step else time.sleep(0.2)
    except KeyboardInterrupt:
        return True
    return False


def parse_ping(out: str) -> dict:
    loss = re.search(r"([\d.]+)% packet loss", out)
    rtt = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", out)
    res = {"loss_pct": float(loss.group(1)) if loss else 100.0}
    if rtt:
        res.update(min_ms=float(rtt.group(1)), avg_ms=float(rtt.group(2)),
                   max_ms=float(rtt.group(3)), mdev_ms=float(rtt.group(4)))
    return res


class TopicStat:
    def __init__(self):
        self.count = 0
        self.bytes = 0
        self.sizes: list[int] = []
        self.stamps: list[float] = []

    def add(self, size: int):
        self.count += 1
        self.bytes += size
        self.sizes.append(size)
        self.stamps.append(time.monotonic())

    def row(self, duration: float) -> dict:
        gaps = [b - a for a, b in zip(self.stamps, self.stamps[1:])]
        return {
            "kbps": self.bytes / duration / 1024,
            "hz": self.count / duration,
            "msgs": self.count,
            "avg_kb": statistics.mean(self.sizes) / 1024 if self.sizes else 0.0,
            "max_kb": max(self.sizes) / 1024 if self.sizes else 0.0,
            "gap_max_ms": max(gaps) * 1000 if gaps else 0.0,
            "gap_std_ms": statistics.pstdev(gaps) * 1000 if len(gaps) > 1 else 0.0,
        }


def measure_topics(wanted: list[str] | None, duration: float | None, discover_s: float) -> dict[str, dict]:
    """직렬화된 바이트를 그대로 받아(raw) 역직렬화 비용 없이 크기·도착 시각만 센다."""
    import rclpy
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
    from rclpy.signals import SignalHandlerOptions
    from rosidl_runtime_py.utilities import get_message

    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)  # Ctrl+C는 측정 종료로 직접 처리한다
    node = rclpy.create_node("net_measure")
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    # best effort 구독은 reliable·best effort 발행자 모두와 연결된다
    qos = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT, history=HistoryPolicy.KEEP_LAST, depth=10)

    spin = lambda: executor.spin_once(timeout_sec=0.1)
    if wait_stop(time.monotonic() + discover_s, spin):
        sys.exit("토픽 탐색 중 중단")
    types = dict(node.get_topic_names_and_types())
    topics = wanted or sorted(t for t in types if t not in SKIP_TOPICS)

    stats: dict[str, TopicStat] = {}
    for topic in topics:
        if topic not in types:
            print(f"  [건너뜀] 보이지 않는 토픽: {topic}")
            continue
        try:
            msg_type = get_message(types[topic][0])
        except (AttributeError, ModuleNotFoundError, ValueError) as e:
            print(f"  [건너뜀] {topic}: 메시지 타입을 불러올 수 없음 ({types[topic][0]}: {e})")
            continue
        stat = stats[topic] = TopicStat()
        node.create_subscription(msg_type, topic, lambda msg, s=stat: s.add(len(msg)), qos, raw=True)

    print(f"  토픽 {len(stats)}개 구독")
    t0 = time.monotonic()
    wait_stop(t0 + duration if duration else None, spin)
    elapsed = time.monotonic() - t0
    node.destroy_node()
    rclpy.shutdown()
    return {t: s.row(elapsed) for t, s in stats.items()}


def run(args):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    iface = args.iface or default_iface()
    if args.at:
        start = datetime.combine(datetime.now().date(), datetime.strptime(args.at, "%H:%M:%S").time())
        wait = (start - datetime.now()).total_seconds()
        if wait < 0:
            sys.exit(f"시작 시각 {args.at}이 이미 지났음")
        print(f"{args.at}까지 {wait:.0f}초 대기")
        time.sleep(wait)
    until = f"{args.duration:.0f}초 또는 Ctrl+C까지" if args.duration else "Ctrl+C까지"
    print(f"[{args.label}] 인터페이스 {iface}, {until} 측정")

    pings = {h: start_ping(h) for h in args.hosts}
    try:
        sampler = IfaceSampler(iface)
        sampler.start()
        topics: dict[str, dict] = {}
        if args.no_ros:
            wait_stop(time.monotonic() + args.duration if args.duration else None)
        else:
            topics = measure_topics(args.topics, args.duration, args.discover)
        sampler.stop.set()
        sampler.join()
        iface_res = sampler.result()
    finally:
        ping_res = {h: stop_ping(p) for h, p in pings.items()}
    elapsed = sampler.t1 - sampler.t0
    print(f"\n측정 종료: {elapsed:.0f}초")

    if topics:
        print(f"\n{'토픽':<55}{'KB/s':>9}{'Hz':>7}{'평균KB':>8}{'최대간격ms':>11}{'지터ms':>8}")
        silent = 0
        for t, r in sorted(topics.items(), key=lambda kv: -kv[1]["kbps"]):
            if not r["msgs"]:
                silent += 1
                continue
            print(f"{t:<55}{r['kbps']:>9.1f}{r['hz']:>7.1f}{r['avg_kb']:>8.1f}"
                  f"{r['gap_max_ms']:>11.0f}{r['gap_std_ms']:>8.1f}")
        if silent:
            print(f"  (메시지 없는 토픽 {silent}개는 CSV에만 기록)")
        path = OUT_DIR / f"{stamp}_{args.label}_topics.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["topic", *next(iter(topics.values())).keys()])
            for t, r in topics.items():
                w.writerow([t, *(round(v, 3) for v in r.values())])
        print(f"  → {path}")
    topic_total = sum(r["kbps"] for r in topics.values())

    print(f"\n인터페이스 {iface}: RX {iface_res['rx_kbps']:.1f} KB/s (최대 {iface_res['rx_peak_kbps']:.1f}), "
          f"TX {iface_res['tx_kbps']:.1f} KB/s (최대 {iface_res['tx_peak_kbps']:.1f})")
    if topics:
        print(f"토픽 합계: {topic_total:.1f} KB/s")
    for h, r in ping_res.items():
        if "avg_ms" in r:
            print(f"ping {h}: 평균 {r['avg_ms']:.2f} / 최대 {r['max_ms']:.2f} / 지터 {r['mdev_ms']:.2f} ms, "
                  f"손실 {r['loss_pct']:.1f}%")
        else:
            print(f"ping {h}: 응답 없음")

    summary = OUT_DIR / "summary.csv"
    new = not summary.exists()
    with summary.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"time": stamp, "label": args.label, "duration_s": round(elapsed, 1), "iface": iface,
                    **{k: round(v, 2) for k, v in iface_res.items()},
                    "topics": len(topics), "topic_total_kbps": round(topic_total, 2),
                    "ping": json.dumps(ping_res, separators=(",", ":"))})
    print(f"  → {summary}")


def compare():
    summary = OUT_DIR / "summary.csv"
    if not summary.exists():
        sys.exit("아직 측정 결과가 없음")
    rows = list(csv.DictReader(summary.open()))
    print(f"{'시각':<17}{'라벨':<20}{'RX KB/s':>9}{'TX KB/s':>9}{'토픽 KB/s':>11}  ping 평균/최대 ms")
    for r in rows:
        pings = json.loads(r["ping"] or "{}")
        ping = ", ".join(f"{h.rsplit('.', 1)[-1]}:{p.get('avg_ms', '-')}/{p.get('max_ms', '-')}"
                         for h, p in pings.items())
        print(f"{r['time']:<17}{r['label']:<20}{float(r['rx_kbps']):>9.1f}{float(r['tx_kbps']):>9.1f}"
              f"{float(r['topic_total_kbps']):>11.1f}  {ping}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-l", "--label", default="run", help="이번 측정 이름 (예: baseline, jpeg60)")
    p.add_argument("-d", "--duration", type=float, help="측정 시간(초). 없으면 Ctrl+C까지")
    p.add_argument("-i", "--iface", help="네트워크 인터페이스 (기본: 기본 경로 인터페이스)")
    p.add_argument("--topics", nargs="+", help="측정할 토픽 (기본: 보이는 토픽 전부)")
    p.add_argument("--hosts", nargs="*", default=[], help="ping 대상 IP (로봇, 서버 등)")
    p.add_argument("--discover", type=float, default=3.0, help="토픽 탐색 대기 시간(초)")
    p.add_argument("--no-ros", action="store_true", help="토픽 구독 없이 인터페이스·ping만 측정")
    p.add_argument("--out", type=Path, help="결과 폴더 (기본: backend/net_results)")
    p.add_argument("--at", help="이 시각(HH:MM:SS)에 측정 시작. 여러 PC를 같은 구간으로 맞출 때 쓴다")
    p.add_argument("--compare", action="store_true", help="summary.csv 비교 표 출력")
    args = p.parse_args()
    if args.out:
        global OUT_DIR
        OUT_DIR = args.out.expanduser()
    compare() if args.compare else run(args)


if __name__ == "__main__":
    main()
