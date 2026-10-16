# ROS 2 Discovery 설정 (Multi Robot Client Setup)

Trick or Bot은 강의 자료 **[Multi Robot Client Setup](https://indecisive-freedom-6e8.notion.site/Multi-Robot-Client-Setup-3d18e215779c800e98e9cea8d38a8390)** 구성을 적용했습니다.
**PC 한 대(서버 PC)가 Fast DDS Discovery Server를 돌리고**, 두 TurtleBot4와 팀의 모든 PC가 그 서버에 클라이언트로 붙습니다.

공식 참고: [TurtleBot4 User Manual – Discovery Server](https://turtlebot.github.io/turtlebot4-user-manual/setup/discovery_server.html)

## 1. 통신 구조

```
                 서버 PC hv-02 (192.168.107.22, 유선)
                 Discovery Server  id 0, UDP 11811
                 + 자기 자신의 클라이언트
                ┌──────────────┼──────────────┐
          robot1 (부우)     robot2 (펌킨)     팀 PC들
          192.168.107.101   192.168.107.102   (클라이언트)
          Wi-Fi             Wi-Fi
          + onboard 서버    + onboard 서버
            (Create 3용)      (Create 3용)
```

| 역할 | 장비 | Discovery 설정 |
| --- | --- | --- |
| 서버 PC (강의 자료의 PC3) | `hv-02` `192.168.107.22` | 서버 `--server-id 0 --port 11811`, 자기 자신에게 클라이언트로 붙음 |
| 로봇 | `robot1` `.101`, `robot2` `.102` | offboard 서버 = 서버 PC(id 0), onboard 서버 = 로봇 자신(Create 3용) |
| 팀 PC (강의 자료의 PC1·PC2) | 그 밖의 팀 PC | 서버 PC의 클라이언트 |

- `ROS_DOMAIN_ID`는 모두 **`2`**입니다. 강의 자료의 예시 값 `0`이 아닙니다.
- 로봇은 서버를 두 개 씁니다. 서버 PC는 전체 로봇 discovery용이고, 로봇의 onboard 서버는 Create 3용입니다. 의도된 설계이고 중복 구성이 아닙니다.
- 로봇 두 대는 구조상 Wi‑Fi로만 연결되고 이 구간이 트래픽 병목입니다(2026-10-14 측정).

**로봇마다 서버를 두는 방식(Standard Setup)보다 나은 점**
- 서버 PC 한 곳에서 모든 로봇의 ROS graph가 보입니다. 로봇별 서버에 따로 붙을 때처럼 "한 번에 한 로봇만 보이는" 문제가 생기지 않습니다.
- 팀 PC가 특정 로봇의 서버를 바라보도록 따로 설정할 필요가 없습니다. 모두 같은 주소 하나만 넣으면 됩니다.
- 서버 PC를 중앙 관리 지점으로 삼아 로그 수집, rosbag 기록, 모니터링을 붙이기 쉽습니다.

> ⚠️ **모든 ROS 통신이 서버 PC를 거칩니다.** 로봇을 쓰는 동안 서버 PC의 Discovery Server가 계속 켜져 있어야 합니다.

## 2. 서버 PC (hv-02)

### A) 서버 도구 설치

```bash
sudo apt update
sudo apt install -y fastdds-tools
```

### B) 설정 파일

```bash
sudo nano /etc/turtlebot4_discovery/setup.bash
```

```bash
source /opt/ros/jazzy/setup.bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export ROS_DOMAIN_ID=2
export ROS_DISCOVERY_SERVER="127.0.0.1:11811;;;"
export ROS_LOCALHOST_ONLY=0
export ROS_SUPER_CLIENT=True
```

강의 자료에는 `ROS_DISCOVERY_SERVER=<PC3_IP>:11811`로 되어 있습니다. hv-02는 자기 자신에게 붙으므로 `127.0.0.1:11811`을 씁니다. 둘 다 서버 id 0 자리(첫 칸)를 가리킵니다.

### C) 서버 실행 (로봇을 쓰는 동안 계속 켜 둠)

```bash
source ~/.bashrc
which -a fastdds
/usr/bin/fastdds discovery --server-id 0 --ip-address 192.168.107.22 --port 11811
```

hv-02의 `~/.bashrc`에 `server_start` alias로 등록되어 있습니다.

### D) 확인

```bash
# 1) 환경
env | grep -E 'RMW_IMPLEMENTATION|ROS_DOMAIN_ID|ROS_DISCOVERY_SERVER|ROS_LOCALHOST_ONLY|ROS_SUPER_CLIENT'

# 2) 서버가 UDP 11811에서 듣고 있는지
ss -lunp | grep 11811
# UNCONN 0 0 0.0.0.0:11811 0.0.0.0:* users:(("fast-discovery-",pid=...,fd=...))

# 3) ROS daemon 재시작
ros2 daemon stop
ros2 daemon start
```

## 3. 로봇 (TurtleBot4) — 로봇마다 한 번

설정 파일을 직접 고치지 않고 **`turtlebot4-setup`으로** 바꿉니다. 이 도구는 Discovery Server 설정을 Create 3에도 함께 적용하고, `create3_republisher`가 동작하는 데 필요한 설정까지 관리합니다.

### 1) 서버 PC의 클라이언트로 설정

1. 로봇에 SSH로 접속해 `turtlebot4-setup`을 실행합니다.
2. **ROS Setup** → **Discovery Server**로 들어갑니다.
3. 값을 다음과 같이 바꿉니다.

   | 항목 | 값 |
   | --- | --- |
   | Enabled | `True` |
   | Onboard Server - Port / Server ID | **바꾸지 않음** (로봇마다 이미 부여된 id) |
   | Offboard Server - IP | `192.168.107.22` |
   | Offboard Server - Port | `11811` |
   | Offboard Server - Server ID | `0` |

4. **Save** → `ESC` 두 번 → **Apply Settings**
5. 로봇에서 `cat /etc/turtlebot4/setup.bash`를 실행해 결과를 확인합니다. 강의 자료의 예시(onboard id 8)에서는 아래처럼 나옵니다. 서버 PC가 0번 칸에, 로봇 자신(`127.0.0.1`)이 onboard id 칸에 들어갑니다.

   ```bash
   export ROS_DOMAIN_ID="2"
   export ROS_DISCOVERY_SERVER="192.168.107.22:11811;;;;;;;;127.0.0.1:11811;"
   export RMW_IMPLEMENTATION="rmw_fastrtps_cpp"
   [ -t 0 ] && export ROS_SUPER_CLIENT=True || export ROS_SUPER_CLIENT=False
   ```

   세미콜론으로 나뉜 **칸의 순서가 서버 id**입니다. onboard id가 다르면 `127.0.0.1` 칸의 위치도 달라집니다.
6. 로봇 LED가 모두 켜질 때까지 기다립니다.

`ROS_DOMAIN_ID`(2)는 같은 메뉴의 **Bash Setup**에서 맞춥니다.

### 2) 로봇 → 서버 PC 통신 확인

```bash
nc -vzu 192.168.107.22 11811     # "succeeded"가 나오면 성공 (UDP)
```

UDP는 응답이 없어도 `succeeded`로 나올 수 있습니다. `refused`가 나오면 확실한 실패이고, `succeeded`는 서버 PC까지 길이 막히지 않았다는 정도만 뜻합니다. 실제 연결은 6장의 `ros2 topic list`로 확인합니다.

### 3) onboard 서버 상태 확인

```bash
systemctl status discovery.service --no-pager
ps aux | grep -E "fastdds.*discovery|fastdds.py discovery|fast-discovery-server" | grep -v grep
```

### 4) bringup 재시작

```bash
turtlebot4-service-restart
turtlebot4-daemon-restart
```

## 4. 팀 PC (클라이언트)

로봇이 아니라 **PC에서** 수정합니다.

```bash
sudo nano /etc/turtlebot4_discovery/setup.bash
```

```bash
source /opt/ros/jazzy/setup.bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export ROS_DOMAIN_ID=2
export ROS_DISCOVERY_SERVER=192.168.107.22:11811
export ROS_LOCALHOST_ONLY=0
export ROS_SUPER_CLIENT=True
```

열려 있는 **모든 터미널**에 적용합니다.

```bash
source ~/.bashrc
ros2 daemon stop
ros2 daemon start
env | grep -E 'RMW_IMPLEMENTATION|ROS_DOMAIN_ID|ROS_DISCOVERY_SERVER|ROS_LOCALHOST_ONLY|ROS_SUPER_CLIENT'
```

## 5. `ROS_SUPER_CLIENT` — 프로젝트 규칙

강의 자료는 `ROS_SUPER_CLIENT=True`를 기본으로 둡니다. Discovery Server 환경에서 `ros2 node list`·`ros2 topic list`로 전체 그래프를 보려면 super client여야 하기 때문입니다. 이 프로젝트에서는 터미널 용도에 따라 나눕니다.

| 터미널 | 값 | 이유 |
| --- | --- | --- |
| 확인용 (`ros2 topic list`, `ros2 node list`, `echo`) | `True` | 전체 그래프가 보여야 함 |
| launch 실행 (`ros2 launch tob_bringup ...`) | `False` | `True`로 Nav2를 켜면 lifecycle 전환 응답이 유실되어 Nav2가 inactive로 남고 목표가 거절됨 |

`navigation.launch.py`와 `pumpkin_nav2.launch.py`는 터미널 값과 상관없이 자기 프로세스를 `False`로 바꿔 실행합니다. 그래도 launch 터미널에서는 `export ROS_SUPER_CLIENT=False`를 해 둡니다.

## 6. 전체 확인

PC와 로봇 양쪽에서 실행합니다.

```bash
ros2 topic list                    # daemon이 목록을 모으는 중이면 비어 있을 수 있다. 두 번쯤 실행
ros2 topic list | grep -E "^/robot[12]/(scan|odom|dock_status)$"

# 목록에 보이는 것 ≠ 데이터가 오는 것. 값이 실제로 들어오는지 본다
ros2 topic hz /robot1/scan
ros2 topic hz /robot2/scan
ros2 topic echo --once /robot1/dock_status
```

## 7. 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| `ros2 topic list`가 비어 있음 | 한두 번 더 실행 → `ros2 daemon stop; ros2 daemon start` → 그 터미널이 `ROS_SUPER_CLIENT=True`인지 → 서버 PC에서 `ss -lunp \| grep 11811` |
| 한 로봇만 보임 | 그 로봇에서 `nc -vzu 192.168.107.22 11811`, `cat /etc/turtlebot4/setup.bash`의 offboard 칸, 로봇 Wi‑Fi |
| 토픽은 보이는데 `hz`·`echo`에 데이터가 안 옴 | 목록은 서버가 알려 준 정보일 뿐이고 데이터는 로봇과 직접 주고받음 → 로봇 드라이버가 다 올라왔는지(LED), 로봇 Wi‑Fi 상태 |
| 서버 PC를 재부팅했거나 서버를 다시 켬 | 모든 PC에서 `ros2 daemon stop; ros2 daemon start`, 로봇은 `turtlebot4-daemon-restart` |
| Nav2 목표가 "Action server is inactive"로 거절됨 | launch 터미널의 `ROS_SUPER_CLIENT`가 `False`인지 |
| 설정을 바꿨는데 그대로임 | `source ~/.bashrc`(또는 새 터미널) 후 daemon 재시작 |
