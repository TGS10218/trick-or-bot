"""웹캠 제보 연결 시험(launch_testing): 실제 노드와 토픽으로 레벨별 허용 웹캠을 확인한다.

구성: boo_controller_node(control.yaml) + webcam_localizer_node 2개(webcam1, webcam2) + 시험 노드.
시험 노드가 가짜 탐지와 GameState를 보내고, localizer 출력(/tob/target/webcam_observation)과
컨트롤러의 로그로 결과를 확인한다. 컨트롤러 내부 값은 읽지 않는다(내부 로직은 test_webcam_level_filter.py).

전제: tob_localization/config/camera_mapping.yaml에 webcam1·webcam2 보정이 모두 있어야 한다.
없는 카메라의 localizer는 'Calibration missing camera ...'로 죽고 02·03·04·05번과 종료 검사가 실패한다.
(webcam1 보정은 development의 02cbcb5 'add webcam01 configs'에서 들어왔다. 그 이전 브랜치에서는 실패한다.)

실행: 설치된 패키지를 쓰므로 코드나 control.yaml을 바꿨다면 먼저 colcon build 한다.
    source /opt/ros/jazzy/setup.bash && source ros2_ws/install/setup.bash
    launch_test ros2_ws/src/tob_control/test/launch/webcam_level_gating.launch.py

🔴 안전: 시험 노드가 /tob/game/state를 발행하므로 실제 로봇이 있는 ROS 도메인에서 돌리면 안 된다.
이 파일은 불러오는 즉시 ROS_DOMAIN_ID를 시험 전용 값(기본 72, TOB_TEST_ROS_DOMAIN_ID로 변경)으로,
탐색 범위를 localhost로 고정한다.

시험 번호 순서대로 하나의 시나리오다(레벨 미확인 → Lv2 → Lv3 → Lv1). 개별 시험만 따로 돌리지 않는다.
이 파일은 test_*.py가 아니라서 pytest가 모으지 않는다. 위 launch_test 명령으로만 실행한다.
"""

import os
import time
import unittest

# 어떤 노드나 rclpy 문맥보다 먼저 시험 전용 도메인으로 고정한다(자식 프로세스가 이 환경을 물려받는다).
os.environ['ROS_DOMAIN_ID'] = os.environ.get('TOB_TEST_ROS_DOMAIN_ID', '72')
os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'

from ament_index_python.packages import get_package_share_directory  # noqa: E402
from launch import LaunchDescription  # noqa: E402
from launch_ros.actions import Node  # noqa: E402
import launch_testing  # noqa: E402
import launch_testing.actions  # noqa: E402
import launch_testing.asserts  # noqa: E402
import rclpy  # noqa: E402
from rclpy.qos import QoSProfile, ReliabilityPolicy  # noqa: E402
from tob_interfaces.msg import GameState, TargetObservation  # noqa: E402

CAMERAS = ('webcam1', 'webcam2')
WEBCAM_TOPIC = '/tob/target/webcam_observation'
# 보정(camera_mapping.yaml) 유효 영역 안의 박스: 하단 중앙 픽셀이 (320, 약 100)이다. 두 카메라 모두 변환에 성공한다.
VALID_BBOX = {'confidence': 0.9, 'bbox_center_x': 0.5, 'bbox_center_y': 0.1583, 'bbox_width': 0.1, 'bbox_height': 0.1}
# 지도 범위(holloween 지도: 해상도 0.05, 93x121, 원점 (-5.015, -2.364)). 좌표가 이 안이면 변환 결과로 본다.
MAP_X, MAP_Y = (-5.015, -0.365), (-2.364, 3.686)
STEP_TIMEOUT_S = 20.0


def generate_test_description():
    """설치된 control.yaml로 컨트롤러와 웹캠 변환 노드 두 개를 띄운다."""
    control_yaml = os.path.join(get_package_share_directory('tob_control'), 'config', 'control.yaml')
    controller = Node(package='tob_control', executable='boo_controller_node', name='boo_controller',
                      parameters=[control_yaml], output='screen')
    localizers = [Node(package='tob_localization', executable='webcam_localizer_node',
                       namespace=f'/tob/{cam}', output='screen',
                       parameters=[{'camera_id': cam, 'detection_timeout_s': 1.0}])
                  for cam in CAMERAS]
    description = LaunchDescription([controller, *localizers, launch_testing.actions.ReadyToTest()])
    return description, {'controller': controller}


def controller_log(proc_output, controller):
    """컨트롤러가 지금까지 낸 출력 전체."""
    return ''.join(out.text.decode(errors='replace') for out in proc_output[controller])


class TestWebcamLevelGating(unittest.TestCase):
    """실행 중인 노드들에 가짜 입력을 넣고 결과를 확인한다(번호 순서대로 진행)."""

    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.node = rclpy.create_node('webcam_launch_probe')
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
        cls.detection_pubs = {
            cam: cls.node.create_publisher(
                TargetObservation, f'/tob/{cam}/perception/pumpkin_detection', qos)
            for cam in CAMERAS}
        cls.game_pub = cls.node.create_publisher(GameState, '/tob/game/state', qos)
        cls.qos = qos
        cls.localized = {}      # 출처 → 마지막으로 받은 localizer 출력
        cls.localized_count = {cam: 0 for cam in CAMERAS}

    @classmethod
    def tearDownClass(cls):
        cls.node.destroy_node()
        rclpy.shutdown()

    # ---- 도우미 ----
    def spin(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)

    def wait_until(self, condition, step=None, timeout=STEP_TIMEOUT_S):
        """condition이 참이 될 때까지 0.2초마다 step()(입력 발행)을 하며 기다린다."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if step is not None:
                step()
            self.spin(0.2)
            if condition():
                return True
        return condition()

    def wait_for_log(self, proc_output, controller, text, step):
        """text가 컨트롤러 로그에 나타날 때까지 step()(입력 발행)을 계속한다.

        메시지는 VOLATILE이라, 노드를 띄운 직후 발행자와 구독자의 연결(DDS 탐색)이 끝나기 전에 보낸 것은
        사라진다. 한 번만 보내고 기다리면 연결이 늦은 회차에서 시험이 우연히 실패하므로 계속 보낸다.
        """
        return self.wait_until(lambda: text in controller_log(proc_output, controller), step)

    def send_detections(self, cameras=CAMERAS):
        for cam in cameras:
            msg = TargetObservation()
            msg.header.stamp = self.node.get_clock().now().to_msg()
            msg.header.frame_id = f'{cam}_camera_frame'
            msg.source, msg.detected = cam, True
            for name, value in VALID_BBOX.items():
                setattr(msg, name, value)
            self.detection_pubs[cam].publish(msg)

    def send_level(self, level):
        msg = GameState()
        msg.round_id, msg.phase, msg.level = 'launch-test-round', GameState.RUNNING, level
        self.game_pub.publish(msg)

    def on_localized(self, msg):
        self.localized[msg.source] = msg
        if msg.source in self.localized_count:
            self.localized_count[msg.source] += 1

    # ---- 시나리오 ----
    def test_01_controller_subscribes_to_webcam_topic(self):
        """시험 노드가 아직 구독하기 전이므로, 이 토픽의 구독자는 컨트롤러뿐이다."""
        def subscribed():
            infos = self.node.get_subscriptions_info_by_topic(WEBCAM_TOPIC)
            return [i for i in infos if i.topic_type == 'tob_interfaces/msg/TargetObservation']
        self.assertTrue(self.wait_until(lambda: len(subscribed()) >= 1),
                        f'{WEBCAM_TOPIC}를 구독하는 노드가 {STEP_TIMEOUT_S} s 안에 나타나지 않았다')

    def test_02_localizers_publish_map_coordinates_for_each_camera(self):
        self.node.create_subscription(TargetObservation, WEBCAM_TOPIC, self.on_localized, self.qos)
        self.assertTrue(
            self.wait_until(lambda: all(cam in self.localized for cam in CAMERAS), self.send_detections),
            f'두 카메라의 localizer 출력이 모두 오지 않았다: 받은 출처={sorted(self.localized)}')
        for cam in CAMERAS:
            msg = self.localized[cam]
            self.assertEqual(msg.source, cam)
            self.assertTrue(msg.detected and msg.map_valid, f'{cam}: 변환에 실패했다')
            self.assertEqual(msg.distance_m, 0.0, f'{cam}: 웹캠은 거리를 제공하지 않는다')
            self.assertEqual(msg.target_position.header.frame_id, 'map')
            x, y = msg.target_position.point.x, msg.target_position.point.y
            self.assertTrue(MAP_X[0] <= x <= MAP_X[1] and MAP_Y[0] <= y <= MAP_Y[1],
                            f'{cam}: 좌표 ({x:.2f}, {y:.2f})가 지도 밖이다')

    def test_03_reports_are_ignored_until_the_level_is_known(self, proc_output, controller):
        """두 카메라 모두 컨트롤러에 닿았다는 증명이기도 하다(이후 "로그가 없어야 한다" 검사의 전제)."""
        for cam in CAMERAS:
            text = f"웹캠 출처 '{cam}'는 레벨 0의 허용 목록 []에 없어"
            self.assertTrue(self.wait_for_log(proc_output, controller, text, self.send_detections),
                            f'레벨을 모르는 동안 {cam}를 무시했다는 로그가 없다')

    def test_04_level2_accepts_only_webcam2(self, proc_output, controller):
        self.assertTrue(self.wait_for_log(proc_output, controller, '허용 웹캠: webcam2',
                                          lambda: self.send_level(2)), '레벨 2 적용 로그가 없다')
        text = "웹캠 출처 'webcam1'는 레벨 2의 허용 목록 ['webcam2']에 없어"
        self.assertTrue(self.wait_for_log(proc_output, controller, text,
                                          lambda: self.send_detections(('webcam1',))),
                        'Lv2에서 webcam1을 무시했다는 로그가 없다')
        # 허용된 webcam2는 계속 보내도 무시 로그가 없어야 한다(경로는 test_03에서 연결 확인됨).
        before = self.localized_count['webcam2']
        self.wait_until(lambda: False, lambda: self.send_detections(('webcam2',)), timeout=2.0)
        self.assertGreater(self.localized_count['webcam2'], before, 'webcam2 출력이 오지 않아 시험이 무의미하다')
        self.assertNotIn("웹캠 출처 'webcam2'는 레벨 2", controller_log(proc_output, controller))

    def test_05_level3_accepts_both_cameras(self, proc_output, controller):
        self.assertTrue(self.wait_for_log(proc_output, controller, '허용 웹캠: webcam1, webcam2',
                                          lambda: self.send_level(3)), '레벨 3 적용 로그가 없다')
        before = dict(self.localized_count)
        self.wait_until(lambda: False, self.send_detections, timeout=2.0)
        for cam in CAMERAS:
            self.assertGreater(self.localized_count[cam], before[cam], f'{cam} 출력이 오지 않았다')
        self.assertNotIn('레벨 3의 허용 목록', controller_log(proc_output, controller))

    def test_06_level1_accepts_no_webcam(self, proc_output, controller):
        self.assertTrue(self.wait_for_log(proc_output, controller, '허용 웹캠: 없음',
                                          lambda: self.send_level(1)), '레벨 1 적용 로그가 없다')
        text = "웹캠 출처 'webcam2'는 레벨 1의 허용 목록 []에 없어"
        self.assertTrue(self.wait_for_log(proc_output, controller, text,
                                          lambda: self.send_detections(('webcam2',))),
                        'Lv1에서 webcam2를 무시했다는 로그가 없다')


@launch_testing.post_shutdown_test()
class TestProcessesExitCleanly(unittest.TestCase):
    """종료 신호(SIGINT)에 모든 노드가 오류 없이 끝나는지 확인한다."""

    def test_exit_codes(self, proc_info):
        launch_testing.asserts.assertExitCodes(proc_info)
