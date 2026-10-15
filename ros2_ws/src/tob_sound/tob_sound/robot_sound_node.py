# 게임 사건에 맞춰 두 로봇(Create 3) 스피커로 삐 소리를 내는 노드
#   부우 로봇 = /robot1/cmd_audio, 펌킨 로봇 = /robot2/cmd_audio
#   웹(브라우저)이 소리를 내는 사건과 같은 토픽을 듣고, 같은 순간에 로봇도 소리를 낸다
#
# 실행: ros2 run tob_sound robot_sound_node
#
# Create 3 스피커는 "주파수(Hz)와 길이(초)" 음표만 낼 수 있다 (볼륨 조절 없음).
# 600 Hz보다 낮은 음은 잘 안 들려서 대부분 1~2 kHz로 만들었다.
# 3·2·1 카운트다운은 웹 화면 안에서만 돌아서 ROS로 알 수 없다. 그래서 시작(RUNNING) 순간에만 소리를 낸다.
import math
import time

import rclpy
from builtin_interfaces.msg import Duration
from geometry_msgs.msg import PoseStamped
from irobot_create_msgs.msg import AudioNote, AudioNoteVector
from nav2_msgs.msg import CollisionMonitorState
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from tob_interfaces.msg import BooState, GameEvent, GameState, TargetObservation


# 높이가 미끄러지듯 바뀌는 소리: start Hz → end Hz 를 짧은 음 여러 개로 나눠 이어 붙인다
def glide(start, end, sec, steps=8):
    notes = []
    for i in range(steps):
        freq = round(start + (end - start) * i / (steps - 1))
        notes.append((freq, sec / steps))
    return notes


# 소리 전체 길이(초)
def length(notes):
    total = 0.0
    for freq, sec in notes:
        total += sec
    return total


# 앞의 sec초를 빼고 남은 음표 (끊긴 노래를 중간부터 이어서 낼 때)
def notes_after(notes, sec):
    rest = []
    note_start = 0.0  # 이 음이 시작하는 시각 (초)
    for freq, note_sec in notes:
        note_end = note_start + note_sec
        if note_end > sec:
            played = max(sec - note_start, 0.0)  # 이 음에서 이미 지나간 시간
            rest.append((freq, note_sec - played))
        note_start = note_end
    return rest


REST = 0  # 주파수 0 = 쉼

# 두근두근 한 번 (쿵-쿵)
BEAT = [(400, 0.10), (REST, 0.08), (350, 0.12)]

# 한 로봇만 내는 소리
BOO_HUH = [(1000, 0.12), (REST, 0.06)] + glide(1100, 1500, 0.18, 5)               # 의심 "부 우↗?" (끊어서 말해 잡힘 "부!"와 구별)
BOO_CHASE = [(1200, 0.04), (1500, 0.04), (1300, 0.04), (1600, 0.04),               # 추적 "삐리리리링↗" 호루라기처럼 떨면서 올라감
             (1400, 0.04), (1700, 0.04), (1500, 0.04), (1800, 0.10)]               # (의심 "부 우↗?"와 확실히 다르게)
BOO_HMM = glide(900, 760, 0.30, 5) + glide(760, 1120, 0.35, 6)                    # 수색 "흐음~?"
# 돌진(Lv5, 30초마다): 예고 "빠라바라바라밤!" (도레미레도레미, 로봇에서 잘 들리게 한 옥타브 위) → 0.4초 쉬고 "부우우우~!!"
BOO_DASH = ([(1047, 0.09), (REST, 0.025), (1175, 0.09), (REST, 0.025), (1319, 0.09), (REST, 0.025), (1175, 0.09), (REST, 0.025),
             (1047, 0.09), (REST, 0.025), (1175, 0.09), (REST, 0.025), (1319, 0.45), (REST, 0.40)]
            + glide(900, 1300, 0.25, 5) + [(1300, 0.04), (1240, 0.04)] * 6 + glide(1300, 1000, 0.30, 5))
CANDY_GET = [(1047, 0.06), (1319, 0.06), (1568, 0.06), (2093, 0.06), (2637, 0.18)]  # 사탕 획득
WALL_BUMP = [(700, 0.08), (REST, 0.03)] + glide(900, 1500, 0.10, 4) + glide(1500, 1000, 0.20, 5)  # 벽 "꽁! 뵤옹"
ITEM_GET = [(1568, 0.06), (2093, 0.06), (1568, 0.06), (2093, 0.15)]               # 아이템 획득
HOURGLASS_ON = glide(1600, 500, 0.50) + [(REST, 0.10), (500, 0.20)]               # 모래시계: 시간 멈춤
HOURGLASS_OFF = glide(500, 1600, 0.40)                                            # 모래시계 끝
# 트릿존 완료 팡파레 "빠바바밤-빠밤!"
TREAT_DONE = [(1568, 0.10), (2093, 0.10), (2637, 0.10), (3136, 0.15), (REST, 0.05), (2637, 0.10), (3136, 0.40)]
# 트릿존에 머무는 동안 펌킨이 "트릭 올 트릿"을 외친다: 녹음 리듬 그대로 "딴-딴-딴↗" (세 음절 같은 길이, 마지막만 살짝 위·길게)
#   1/3 · 2/3 · 다 참에 한 번씩, 높이는 도 · 미 · 솔 (웹 불빛 소리와 같은 높이). 세 번째 뒤에 TREAT_DONE
TREAT_CALL = {1: [(2093, 0.17), (REST, 0.05), (2093, 0.17), (REST, 0.05), (2349, 0.24)],
              2: [(2637, 0.17), (REST, 0.05), (2637, 0.17), (REST, 0.05), (2960, 0.24)],
              3: [(3136, 0.17), (REST, 0.05), (3136, 0.17), (REST, 0.05), (3520, 0.24)]}
CLOAK_ON = [(2637, 0.05), (3136, 0.05)] * 3 + glide(3136, 1800, 0.35)               # 투명망토 "샤라락~ 스윽" (사라짐)
CLOAK_OFF = glide(1800, 2600, 0.10) + [(REST, 0.03), (2637, 0.10)]                # 투명망토 끝 "뿅!" (다시 보임)
PUMPKIN_PHEW = glide(900, 500, 0.50)                                               # 따돌림 "휴우~"
CCTV_ALERT = [(2800, 0.15), (REST, 0.08), (1600, 0.05), (REST, 0.04), (1800, 0.05), (REST, 0.04), (2000, 0.06)]  # CCTV 들킴 "삑! 킥킥"

# 두 로봇이 같이 내는 소리: (부우 음표, 펌킨 음표). 앞의 REST = 상대 차례 기다리기
DUO_START = ([(784, 0.12), (988, 0.12), (1047, 0.45)],                            # 시작 "띠띠띵~" (한 옥타브 차이)
             [(1568, 0.12), (1976, 0.12), (2093, 0.45)])
# 클리어: 펌킨 "빠밤!" → 부우 "빠밤!"(한 옥타브 아래) → 한 음 올려 한 번 더 → 둘이 같이 "빠바바밤~!" (도미솔 화음)
DUO_CLEAR = ([(REST, 0.40), (1047, 0.10), (1319, 0.25), (REST, 0.45), (1175, 0.10), (1397, 0.25), (REST, 0.05),
              (1047, 0.10), (1319, 0.12), (1047, 0.10), (1319, 0.60)],
             [(2093, 0.10), (2637, 0.25), (REST, 0.45), (2349, 0.10), (2794, 0.25), (REST, 0.45),
              (2637, 0.10), (3136, 0.12), (2637, 0.10), (3136, 0.60)])
DUO_HIT = (glide(1300, 1000, 0.20),                                               # 잡힘: 부우 "부!" → 펌킨 "읏↘" 작게 움찔
           [(REST, 0.35)] + glide(2000, 1700, 0.20, 5))
DUO_GATE = ([(REST, 0.75), (1000, 0.10), (REST, 0.04)] + glide(1000, 1400, 0.25),  # 문 열림: 펌킨 "반짝↗" → 부우 "엥?!"
            glide(1800, 2800, 0.30) + [(2637, 0.06), (3136, 0.20)])
DUO_DEAD = ([(1047, 0.10), (REST, 0.03), (1319, 0.30)],                           # 죽음(하트 0): 부우 "빠밤!" → 펌킨 "아이고↘"
            [(REST, 0.60), (2349, 0.15), (2217, 0.15), (2093, 0.15), (1760, 0.40)])
# 시간 초과: 학교종 "딩동댕동 댕동딩동" (미도레솔 솔레미도)
DUO_SCHOOL_BELL = (
    # 부우: 펌킨이 칠 동안 기다렸다가 "댕동딩"(솔레미), 마지막 "동"(도)
    [(REST, 1.75), (784, 0.35), (REST, 0.05), (1175, 0.35), (REST, 0.05), (1319, 0.35), (REST, 0.05), (1047, 0.50)],
    # 펌킨: "딩동댕동"(미도레솔, 한 옥타브 위), 부우가 칠 동안 기다렸다가 마지막 "동"(도)은 같이
    [(2637, 0.35), (REST, 0.05), (2093, 0.35), (REST, 0.05), (2349, 0.35), (REST, 0.05), (1568, 0.35),
     (REST, 1.40), (2093, 0.50)],
)
# GAME OVER 오버음: 둘이 같이 "와-와-와-와아앙↘" (반음씩 세 번 내려가고, 마지막 음은 흔들림). 죽음·학교종 뒤에 이어서 나온다
DUO_GAME_OVER = (
    [(1175, 0.28), (REST, 0.04), (1109, 0.28), (REST, 0.04), (1047, 0.28), (REST, 0.04)] + [(988, 0.08), (950, 0.08)] * 5,
    [(2349, 0.28), (REST, 0.04), (2217, 0.28), (REST, 0.04), (2093, 0.28), (REST, 0.04)] + [(1976, 0.08), (1900, 0.08)] * 5,
)

# 레벨마다 쓰는 웹캠 (부우 제어 control.yaml의 levelN.webcam_sources와 같아야 한다. 저기를 바꾸면 여기도 바꾼다)
#   Lv1은 웹캠을 쓰지 않는다
CCTV_SOURCES = {2: ['webcam2'], 3: ['webcam1', 'webcam2'], 4: ['webcam1', 'webcam2'], 5: ['webcam1', 'webcam2']}
CCTV_COOLDOWN_S = 3.0  # 인식이 깜빡이면 들킴·안 들킴을 오가서, 들킴 소리는 3초에 한 번만
STATE_SOUND_GAP_S = 1.5  # 부우 상태 소리(의심·추적·수색)는 부우가 소리 내는 중이거나 끝난 뒤 1.5초 안이면 내지 않는다
#   실물에서 인식이 깜빡이면 상태가 짧게 오가서 같은 소리가 계속 반복됐다
PHEW_COOLDOWN_S = 3.0  # 펌킨 "휴우~"도 깜빡임 때문에 반복되지 않게 3초에 한 번만
HUH_COOLDOWN_S = 3.0  # 인식이 깜빡이면 순찰·의심을 오가서, 웹과 같이 의심 소리는 3초에 한 번만
DASH_REASON = '돌진'             # 부우 제어 노드는 돌진할 때 BooState를 수색(SEARCH)으로 두고 reason을 "돌진: ..."으로 보낸다
TIMEOUT_REASON = '제한시간 초과'  # game_manager가 시간 초과로 끝날 때 보내는 이유 글 (잡혀서 끝나면 '하트 소진')


# 끝 소리(죽음·학교종) 뒤에 gap초 쉬고 GAME OVER 오버음을 이어 붙인다
#   한 번에 보내야 두 로봇이 같은 순간에 오버음을 낸다
def with_game_over(duo, gap):
    boo_notes, pumpkin_notes = duo
    over_boo, over_pumpkin = DUO_GAME_OVER
    over_at = max(length(boo_notes), length(pumpkin_notes)) + gap  # 오버음이 시작하는 시각 (초)
    boo_all = boo_notes + [(REST, over_at - length(boo_notes))] + over_boo
    pumpkin_all = pumpkin_notes + [(REST, over_at - length(pumpkin_notes))] + over_pumpkin
    return (boo_all, pumpkin_all)


END_DEAD = with_game_over(DUO_DEAD, 0.55)            # 죽음 → 2.0초에 오버음
END_TIMEOUT = with_game_over(DUO_SCHOOL_BELL, 0.40)  # 학교종 → 3.85초에 오버음

# 산왕의 궁전에서 (그리그 「페르 귄트」): 살금살금 스타카토 "도레미파솔미솔 파레파미도미…"
#   (높이, 8분음표 몇 개 길이). 원래 시(B)단조 선율을 로봇이 잘 들리게 두 옥타브 올렸다
MOUNTAIN_KING = [(988, 1), (1109, 1), (1175, 1), (1319, 1),
                 (1480, 1), (1175, 1), (1480, 2),
                 (1397, 1), (1109, 1), (1397, 2),
                 (1319, 1), (1047, 1), (1319, 2),
                 (988, 1), (1109, 1), (1175, 1), (1319, 1),
                 (1480, 1), (1175, 1), (1480, 1), (1976, 1),
                 (1760, 1), (1480, 1), (1175, 1), (1480, 1),
                 (1760, 4)]


# 8분음표 하나 = eighth초. 음은 8분음표의 반만 내고 나머지는 쉬어서 톡톡 끊는다 (마지막 "빠암"도 짧게 "빰")
#   세게 치는 "빰"(8분음표 2개 길이 음): 1바퀴는 10 Hz만 살짝 낮게, 2바퀴부터는 한 옥타브 낮게(659~740 Hz) 무겁게
#   바퀴 끝 "빠"(4개 길이)는 높게 그대로
def staccato(melody, eighth, first_loop):
    notes = []
    for freq, count in melody:
        if count == 2 and first_loop:
            freq = freq - 10
        elif count == 2:
            freq = freq // 2
        notes += [(freq, eighth / 2), (REST, eighth * count - eighth / 2)]
    return notes


# 20초 남음: 부우가 산왕의 궁전을 4번, 한 번 할 때마다 빨라진다 (6.4초 → 5.4 → 4.5 → 3.5초, 합 약 20초)
COUNTDOWN_S = 20
BOO_COUNTDOWN = []
for loop, eighth in enumerate([0.20, 0.17, 0.14, 0.11]):
    BOO_COUNTDOWN += staccato(MOUNTAIN_KING, eighth, loop == 0)
SILENCE = [(REST, 0.01)]  # 지금 나는 소리 끊기 (새 소리가 오면 로봇이 앞 소리를 끊는다)


def make_msg(notes):
    msg = AudioNoteVector()
    msg.append = False  # 지금 나는 소리가 있으면 끊고 이 소리를 낸다
    for freq, sec in notes:
        note = AudioNote()
        note.frequency = freq
        note.max_runtime = Duration(sec=int(sec), nanosec=int((sec % 1) * 1e9))
        msg.notes.append(note)
    return msg


class RobotSoundNode(Node):
    def __init__(self):
        super().__init__('robot_sound_node')
        self.declare_parameter('heartbeat_radius_m', 2.0)  # 웹 레벨 설정의 heartbeat_radius_m와 같은 값
        self.heartbeat_radius = self.get_parameter('heartbeat_radius_m').value
        self.declare_parameter('treat_hold_s', 4.0)  # 레벨 설정의 트릿존 hold_s와 같은 값 (지금 레벨 모두 4초)
        self.treat_hold_s = self.get_parameter('treat_hold_s').value

        self.boo_pub = self.create_publisher(AudioNoteVector, '/robot1/cmd_audio', 10)
        self.pumpkin_pub = self.create_publisher(AudioNoteVector, '/robot2/cmd_audio', 10)

        qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(GameState, '/tob/game/state', self.on_game_state, qos)
        self.create_subscription(GameEvent, '/tob/game/event', self.on_game_event, qos)
        self.create_subscription(BooState, '/tob/boo/state', self.on_boo_state, qos)
        self.create_subscription(PoseStamped, '/tob/boo/pose', self.on_boo_pose, qos)
        self.create_subscription(PoseStamped, '/tob/pumpkin/pose', self.on_pumpkin_pose, qos)
        self.create_subscription(CollisionMonitorState, '/robot2/collision_monitor_state',
                                 self.on_collision, 10)
        self.create_subscription(TargetObservation, '/tob/target/webcam_observation', self.on_webcam, qos)

        # 바뀐 순간을 알려고 이전 값을 기억한다
        self.phase = None
        self.exit_enabled = False
        self.boo_frozen = False
        self.item_count = 0
        self.treat_stage = {}   # 트릿존 id → 지금까지 찬 단계 (0~3)
        self.cloaked = False
        self.level = 0
        self.webcam_blocked = False   # 투명망토가 웹캠도 막는 중
        self.webcam_seen = {}         # 웹캠 이름 → 지금 펌킨을 보고 있는가
        self.last_cctv = 0.0
        self.behavior = None
        self.dashing = False
        self.wall = False
        self.last_huh = 0.0
        self.last_phew = 0.0
        self.pumpkin_busy_until = 0.0   # 펌킨 소리가 끝나는 시각 (두근두근은 빼고)

        # 두근두근: 두 로봇 위치로 거리를 재고, 가까울수록 빨리 뛴다
        self.boo_xy = None
        self.pumpkin_xy = None
        self.next_beat = 0.0
        self.create_timer(0.1, self.heartbeat_tick)

        # 20초 산왕의 궁전
        self.song_on = False        # 부우 로봇이 지금 노래 중인지
        self.boo_busy_until = 0.0   # 다른 부우 소리가 끝나는 시각 (그때까지는 노래를 다시 내지 않는다)

        self.get_logger().info('robot_sound_node 시작: /robot1/cmd_audio (부우), /robot2/cmd_audio (펌킨)')

    def play_boo(self, notes):
        self.boo_pub.publish(make_msg(notes))
        # 이 소리가 노래를 끊었다. 이 소리가 끝나면 update_song이 노래를 이어서 낸다
        self.song_on = False
        self.boo_busy_until = time.monotonic() + length(notes)

    # 부우 상태가 바뀔 때 내는 소리 (의심·추적·수색). 내면 True
    #   부우 소리가 나는 중이거나 끝난 지 STATE_SOUND_GAP_S 안이면 내지 않는다 (산왕의 궁전 노래는 막지 않는다)
    def play_boo_state(self, notes):
        if time.monotonic() < self.boo_busy_until + STATE_SOUND_GAP_S:
            return False
        self.play_boo(notes)
        return True

    def play_pumpkin(self, notes):
        self.pumpkin_pub.publish(make_msg(notes))
        # 이 소리가 끝날 때까지 두근두근을 쉰다 (새 소리가 오면 로봇이 앞 소리를 끊어서)
        sound_end = time.monotonic() + length(notes)
        if self.next_beat < sound_end:
            self.next_beat = sound_end
        self.pumpkin_busy_until = sound_end

    def play_duo(self, duo):
        boo_notes, pumpkin_notes = duo
        self.play_boo(boo_notes)
        self.play_pumpkin(pumpkin_notes)

    def on_game_state(self, msg):
        # 새 판 시작: game_manager는 READY·CLEARED·FAILED에서만 RUNNING으로 바꾼다 (일시정지에서 돌아올 때는 소리 없음)
        if msg.phase == GameState.RUNNING and self.phase in (GameState.READY, GameState.CLEARED, GameState.FAILED):
            self.play_duo(DUO_START)
        if msg.exit_enabled and not self.exit_enabled:
            self.play_duo(DUO_GATE)
        if msg.boo_frozen and not self.boo_frozen:
            self.play_pumpkin(HOURGLASS_ON)
        if not msg.boo_frozen and self.boo_frozen:
            self.play_pumpkin(HOURGLASS_OFF)
        if len(msg.collected_item_ids) > self.item_count:
            self.play_pumpkin(ITEM_GET)
        self.check_treat_steps(msg)
        if msg.pumpkin_cloaked and not self.cloaked:
            self.play_pumpkin(CLOAK_ON)
        if not msg.pumpkin_cloaked and self.cloaked:
            self.play_pumpkin(CLOAK_OFF)
        self.update_song(msg)

        self.phase = msg.phase
        self.exit_enabled = msg.exit_enabled
        self.boo_frozen = msg.boo_frozen
        self.item_count = len(msg.collected_item_ids)
        self.cloaked = msg.pumpkin_cloaked
        self.webcam_blocked = msg.pumpkin_cloaked and msg.cloak_blocks_webcams
        if msg.level != self.level or msg.phase != GameState.RUNNING:
            self.webcam_seen = {}     # 레벨이 바뀌거나 진행 중이 아니면 처음부터 다시 본다
        self.level = msg.level

    # 트릿존에 머문 시간으로 단계를 센다 (game_manager의 treat_stage와 같은 계산: 1/3 · 2/3 · 다 참)
    #   단계가 새로 찬 순간에만 외친다. 다 차면(3단계) 외침 바로 뒤에 완료 팡파레를 이어서 낸다
    def check_treat_steps(self, msg):
        total_ms = round(self.treat_hold_s * 1000)
        for zone_id, elapsed_ms in zip(msg.treat_zone_ids, msg.treat_elapsed_ms):
            if elapsed_ms >= total_ms:
                stage = 3
            elif elapsed_ms >= total_ms * 2 // 3:
                stage = 2
            elif elapsed_ms >= total_ms // 3:
                stage = 1
            else:
                stage = 0
            before = self.treat_stage.get(zone_id, 0)
            if msg.phase == GameState.RUNNING and stage > before:
                if stage == 3:
                    self.play_pumpkin(TREAT_CALL[3] + [(REST, 0.15)] + TREAT_DONE)
                else:
                    self.play_pumpkin(TREAT_CALL[stage])
            self.treat_stage[zone_id] = stage   # 새 판에서 0으로 돌아가면 다시 처음부터 센다

    def on_game_event(self, msg):
        if msg.event_type == GameEvent.CANDY_COLLECTED:
            self.play_pumpkin(CANDY_GET)
        elif msg.event_type == GameEvent.HIT:
            self.play_duo(DUO_HIT)
        elif msg.event_type == GameEvent.CLEARED:
            self.play_duo(DUO_CLEAR)
        elif msg.event_type == GameEvent.FAILED and msg.reason == TIMEOUT_REASON:
            self.play_duo(END_TIMEOUT)
        elif msg.event_type == GameEvent.FAILED:
            self.play_duo(END_DEAD)

    def on_boo_state(self, msg):
        before = self.behavior  # 바뀌기 전 부우 상태
        after = msg.behavior    # 바뀐 뒤 부우 상태
        self.behavior = after
        # 돌진은 수색 중에도 시작할 수 있어서(수색 → 수색) 상태가 아니라 reason으로 시작한 순간을 찾는다
        dashing = after == BooState.SEARCH and msg.reason.startswith(DASH_REASON)
        dash_started = dashing and not self.dashing
        self.dashing = dashing
        if self.phase != GameState.RUNNING:
            return
        if dash_started:
            self.play_boo(BOO_DASH)
            return
        if after == before:
            return

        if after == BooState.SUSPECT and before == BooState.PATROL:
            now = time.monotonic()
            if now - self.last_huh > HUH_COOLDOWN_S and self.play_boo_state(BOO_HUH):
                self.last_huh = now
        elif after == BooState.CHASE:
            self.play_boo_state(BOO_CHASE)
        elif after == BooState.SEARCH:
            self.play_boo_state(BOO_HMM)
        elif after == BooState.PATROL and before in (BooState.CHASE, BooState.SEARCH):
            # 따돌림 "휴우~": 펌킨 소리가 나는 중이거나 끝난 지 STATE_SOUND_GAP_S 안이면, 또는 3초 안에 이미 냈으면 내지 않는다
            now = time.monotonic()
            quiet = now >= self.pumpkin_busy_until + STATE_SOUND_GAP_S
            if quiet and now - self.last_phew > PHEW_COOLDOWN_S:
                self.play_pumpkin(PUMPKIN_PHEW)
                self.last_phew = now

    # CCTV(웹캠)에 들킨 순간: 이 레벨에서 쓰는 웹캠 중 하나라도 펌킨을 보기 시작하면 펌킨이 "삑! 킥킥"
    #   투명망토가 웹캠을 막는 동안은 들키지 않는다 (웹 화면의 CCTV 표시와 같은 기준)
    def on_webcam(self, msg):
        if self.phase != GameState.RUNNING or msg.source not in CCTV_SOURCES.get(self.level, []):
            return
        caught_before = any(self.webcam_seen.values())
        self.webcam_seen[msg.source] = msg.detected and not self.webcam_blocked
        caught_now = any(self.webcam_seen.values())
        now = time.monotonic()
        if caught_now and not caught_before and now - self.last_cctv > CCTV_COOLDOWN_S:
            self.play_pumpkin(CCTV_ALERT)
            self.last_cctv = now

    def on_boo_pose(self, msg):
        self.boo_xy = (msg.pose.position.x, msg.pose.position.y)

    def on_pumpkin_pose(self, msg):
        self.pumpkin_xy = (msg.pose.position.x, msg.pose.position.y)

    def on_collision(self, msg):
        # 라이다가 끊기면 polygon_name이 "invalid source"로 온다. 그때는 벽이 아니다 (웹 백엔드와 같은 판단)
        wall = (msg.action_type != CollisionMonitorState.DO_NOTHING
                and msg.polygon_name not in ('', 'invalid source'))
        if wall and not self.wall and self.phase == GameState.RUNNING:
            self.play_pumpkin(WALL_BUMP)
        self.wall = wall

    def heartbeat_tick(self):
        if self.phase != GameState.RUNNING or self.boo_xy is None or self.pumpkin_xy is None:
            return
        dist = math.dist(self.boo_xy, self.pumpkin_xy)
        if dist >= self.heartbeat_radius:
            return
        now = time.monotonic()
        if now < self.next_beat:
            return
        k = 1 - dist / self.heartbeat_radius  # 0(반경 끝) ~ 1(바로 옆)
        self.pumpkin_pub.publish(make_msg(BEAT))  # play_pumpkin은 다음 박자를 미뤄서 직접 보낸다
        self.next_beat = now + 60 / (70 + 90 * k)  # 웹과 같은 빠르기: 분당 70~160번

    # 20초 산왕의 궁전: 게임의 남은 시간을 노래 시계로 쓴다 (게임 상태가 올 때마다 = 0.1초마다 확인)
    #   일시정지·모래시계 동안은 남은 시간이 멈추니 노래도 끊고, 풀리면 남은 시간에 맞는 곳부터 이어서 낸다
    #   의심·잡힘 같은 다른 부우 소리가 끊어도, 그 소리가 끝나면 같은 방법으로 이어서 낸다
    def update_song(self, msg):
        song_time = (msg.phase == GameState.RUNNING and not msg.boo_frozen
                     and 0 < msg.remaining_s <= COUNTDOWN_S)
        if song_time and not self.song_on and time.monotonic() >= self.boo_busy_until:
            rest = notes_after(BOO_COUNTDOWN, COUNTDOWN_S - msg.remaining_s)
            if rest:
                self.boo_pub.publish(make_msg(rest))
                self.song_on = True
        if not song_time and self.song_on:
            self.boo_pub.publish(make_msg(SILENCE))
            self.song_on = False


def main():
    rclpy.init()
    node = RobotSoundNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):  # Ctrl+C 로 끌 때
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
