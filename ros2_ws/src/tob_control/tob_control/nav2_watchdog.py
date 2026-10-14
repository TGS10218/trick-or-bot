"""Nav2 lifecycle manager가 시작에 실패하거나 멈췄을 때 다시 시작하는 감시 노드.

[역할]
launch가 켠 Nav2의 lifecycle manager(<ns>/lifecycle_manager_navigation)가 "모두 active" 상태가 되는지 지켜보고,
정해진 시간 안에 안 되면 RESET 뒤 STARTUP을 다시 요청한다.
[왜 필요한가]
lifecycle manager는 시작에 한 번 실패하면 "Failed to bring up all requested nodes. Aborting bringup."을 남기고 다시 시도하지 않는다.
그러면 bt_navigator가 inactive로 남아 모든 이동 목표가 거절된다(REJECTED).
2026-10-13 실측(real_nav44_261013_164733): local_costmap이 base_link→odom TF를 못 받아 controller_server가 bond 연결에 실패했고,
Boo가 13분 동안 한 번도 움직이지 못했다.
[입출력]
입력: <ns>/lifecycle_manager_navigation/is_active (std_srvs/Trigger) 조회 결과.
출력: <ns>/lifecycle_manager_navigation/manage_nodes (nav2_msgs/ManageLifecycleNodes) RESET → STARTUP 요청, 로그.
[동작]
1. check_period_s마다 is_active를 묻는다. active이면 아무것도 하지 않는다.
2. active가 아닌 상태가 grace_s(처음에는 startup_grace_s) 동안 이어지면 RESET → retry_wait_s 대기 → STARTUP을 요청한다.
3. 요청한 뒤에는 다시 grace_s 동안 기다리며 확인한다.
[실패 처리]
재시작은 max_retries번까지만 한다. 그래도 active가 안 되면 오류 로그를 남기고 멈춘다(무한 재시도 없음).
서비스 응답이 service_timeout_s 안에 안 오면 실패로 세고 다음 확인 때 다시 판단한다.
Nav2가 active인 동안에는 아무 명령도 보내지 않으므로 게임 중 이동을 방해하지 않는다.
[범위]
Nav2 자체의 설정이나 TF 문제를 고치지는 않는다. 재시작해도 TF가 안 오면 같은 이유로 실패하고, 로그에 그 사실을 남긴다.
"""

from enum import Enum
from typing import Optional

import rclpy
from nav2_msgs.srv import ManageLifecycleNodes
from rclpy.node import Node
from std_srvs.srv import Trigger


class Phase(str, Enum):
    """Nav2Watchdog가 지금 무엇을 하는 중인지를 나타내는 단계."""
    CHECK = 'CHECK'        # 주기적으로 is_active를 묻는다
    RESETTING = 'RESETTING'    # RESET 응답을 기다리는 중
    COOLING = 'COOLING'    # RESET 뒤 retry_wait_s 대기 중
    STARTING = 'STARTING'  # STARTUP 응답을 기다리는 중
    GAVE_UP = 'GAVE_UP'    # max_retries를 다 썼다


class WatchdogLogic:
    """ROS 없이 시험할 수 있는 판단 부분. 시각은 초 단위 float로 받는다."""

    NONE = 'none'
    RESTART = 'restart'
    GIVE_UP = 'give_up'

    def __init__(self, born_s: float, startup_grace_s: float = 60.0, grace_s: float = 40.0,
                 max_retries: int = 5) -> None:
        """기다리는 시간과 재시도 횟수를 받아 판단 상태를 초기화한다. born_s부터 active가 아닌 상태로 센다."""
        self.startup_grace = startup_grace_s
        self.grace = grace_s
        self.max_retries = max_retries
        self.retries = 0                              # 다시 시작을 요청한 횟수(active가 되면 0으로 돌아간다)
        self._inactive_since: Optional[float] = born_s   # active가 아닌 상태가 시작된 시각(active이면 None)
        self._first = True                            # 처음 시작을 기다리는 중인가(startup_grace_s를 쓴다)

    def on_active_result(self, active: bool, now_s: float) -> str:
        """is_active 결과를 넣는다. 돌려주는 값: NONE(그냥 지켜본다) / RESTART(지금 다시 시작) / GIVE_UP(횟수를 다 썼다)."""
        if active:
            self._inactive_since = None
            self._first = False
            self.retries = 0
            return self.NONE
        if self._inactive_since is None:
            self._inactive_since = now_s              # active였다가 꺼졌다: 이때부터 센다
        limit = self.startup_grace if self._first else self.grace
        if now_s - self._inactive_since < limit:
            return self.NONE
        return self.RESTART if self.retries < self.max_retries else self.GIVE_UP

    def restarted(self, now_s: float) -> None:
        """RESET·STARTUP을 요청했다. 다시 grace_s 동안 기다린다."""
        self.retries += 1
        self._inactive_since = now_s
        self._first = False


class Nav2Watchdog(Node):
    """lifecycle manager 상태를 감시하고 필요하면 RESET → STARTUP을 요청한다."""

    def __init__(self) -> None:
        """parameter를 선언해 읽고, lifecycle manager의 is_active·manage_nodes 서비스 client와 주기 timer를 만든다."""
        super().__init__('nav2_watchdog')
        defaults = {
            'manager': 'lifecycle_manager_navigation',
            'check_period_s': 3.0,
            'startup_grace_s': 60.0,    # 처음 시작을 기다리는 시간. 정상 시작은 약 15초 걸린다
            'grace_s': 40.0,            # 재시작 요청 뒤, 또는 active였다가 꺼진 뒤 기다리는 시간
            'retry_wait_s': 5.0,        # RESET 뒤 STARTUP 전에 쉬는 시간(TF가 들어올 시간)
            'max_retries': 5,
            'service_timeout_s': 90.0,  # 서비스 응답을 기다리는 최대 시간
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        p = self.get_parameter
        mgr = p('manager').value
        self._retry_wait = p('retry_wait_s').value
        self._svc_timeout = p('service_timeout_s').value
        self._logic = WatchdogLogic(self._now(), p('startup_grace_s').value, p('grace_s').value,
                                    int(p('max_retries').value))
        self._active = self.create_client(Trigger, f'{mgr}/is_active')
        self._manage = self.create_client(ManageLifecycleNodes, f'{mgr}/manage_nodes')
        self._phase = Phase.CHECK
        self._future = None
        self._future_at = 0.0
        self._cool_until = 0.0
        self._warned_missing = 0.0
        self._was_active: Optional[bool] = None
        self.create_timer(p('check_period_s').value, self._tick)
        self.get_logger().info(
            f'Nav2 감시 시작({mgr}): 처음 {p("startup_grace_s").value:.0f} s 안에 active가 안 되면 RESET → STARTUP을 '
            f'최대 {int(p("max_retries").value)}번 다시 요청한다')

    def _now(self) -> float:
        """node clock의 현재 시각을 초 단위 float로 돌려준다."""
        return self.get_clock().now().nanoseconds / 1e9

    def _tick(self) -> None:
        """check_period_s마다 불리는 timer 처리. 진행 중인 서비스 요청이 있으면 응답을 확인하고, 쉬는 중이면 STARTUP을 보내며, 아니면 is_active를 묻는다."""
        now = self._now()
        if self._phase == Phase.GAVE_UP:
            return
        if self._future is not None:
            self._poll_future(now)
            return
        if self._phase == Phase.COOLING:
            if now >= self._cool_until:
                self._send_manage(ManageLifecycleNodes.Request.STARTUP, Phase.STARTING, now)
            return
        # CHECK
        if not self._active.service_is_ready():
            if now - self._warned_missing >= 30.0:
                self._warned_missing = now
                self.get_logger().warn('lifecycle manager의 is_active 서비스가 아직 안 보인다. Nav2 launch가 켜졌는지 확인할 것')
            return
        self._future = self._active.call_async(Trigger.Request())
        self._future_at = now

    def _poll_future(self, now: float) -> None:
        """진행 중인 서비스 요청의 응답을 확인한다. 응답이 service_timeout_s 안에 안 오거나 호출이 오류면 경고를 남기고 재시작 요청은 실패로 센다. 응답이 오면 RESET·STARTUP·is_active 중 해당하는 것을 처리한다."""
        fut = self._future
        if not fut.done():
            if now - self._future_at > self._svc_timeout:
                self.get_logger().warn(f'서비스 응답이 {self._svc_timeout:.0f} s 안에 오지 않았다. 다음 확인 때 다시 판단한다')
                self._future = None
                if self._phase in (Phase.RESETTING, Phase.STARTING):
                    self._phase = Phase.CHECK
                    self._logic.restarted(now)
            return
        self._future = None
        try:
            res = fut.result()
        except Exception as exc:  # noqa: BLE001
            self.get_logger().warn(f'서비스 호출 오류: {type(exc).__name__}: {exc}')
            if self._phase in (Phase.RESETTING, Phase.STARTING):
                self._phase = Phase.CHECK
                self._logic.restarted(now)
            return
        if self._phase == Phase.RESETTING:
            self.get_logger().info(f'Nav2 RESET 응답: success={res.success}. {self._retry_wait:.0f} s 쉰 뒤 STARTUP을 요청한다')
            self._phase = Phase.COOLING
            self._cool_until = now + self._retry_wait
            return
        if self._phase == Phase.STARTING:
            self.get_logger().info(f'Nav2 STARTUP 응답: success={res.success}')
            self._phase = Phase.CHECK
            self._logic.restarted(now)
            return
        # is_active 응답
        active = bool(res.success)
        if active != self._was_active:
            self._was_active = active
            self.get_logger().info('Nav2가 모두 active이다' if active else 'Nav2가 아직 active가 아니다: 시간을 두고 지켜본다')
        self._maybe_restart(active, now)

    def _maybe_restart(self, active: bool, now: float) -> None:
        """is_active 결과를 WatchdogLogic에 넣고, 횟수를 다 썼으면 오류 로그와 함께 GAVE_UP으로 멈추며, 다시 시작해야 하면 RESET을 요청한다."""
        action = self._logic.on_active_result(active, now)
        if action == WatchdogLogic.GIVE_UP:
            self.get_logger().error(
                f'Nav2를 {self._logic.max_retries}번 다시 시작했지만 active가 되지 않는다. 멈춘다. '
                '/robot1/tf에 odom→base_link가 들어오는지, 네트워크가 정상인지 확인한 뒤 navigation launch를 다시 켤 것')
            self._phase = Phase.GAVE_UP
        elif action == WatchdogLogic.RESTART:
            self.get_logger().warn(
                f'Nav2가 제때 active가 되지 않았다. 다시 시작한다({self._logic.retries + 1}/{self._logic.max_retries}): RESET → STARTUP')
            self._send_manage(ManageLifecycleNodes.Request.RESET, Phase.RESETTING, now)

    def _send_manage(self, command: int, phase: Phase, now: float) -> None:
        """manage_nodes에 command(RESET 또는 STARTUP) 요청을 비동기로 보낸다. 서비스가 안 보이면 요청하지 않고 경고만 남기며 다음 확인 때 다시 한다."""
        if not self._manage.service_is_ready():
            self.get_logger().warn('manage_nodes 서비스가 안 보여 이번에는 요청하지 못했다. 다음 확인 때 다시 한다')
            self._phase = Phase.CHECK if phase == Phase.RESETTING else Phase.COOLING
            return
        req = ManageLifecycleNodes.Request()
        req.command = command
        self._phase = phase
        self._future = self._manage.call_async(req)
        self._future_at = now


def main(args=None) -> None:
    """rclpy를 초기화하고 Nav2Watchdog node를 spin하며, 끝나면 node를 정리하고 종료한다."""
    rclpy.init(args=args)
    node = Nav2Watchdog()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
