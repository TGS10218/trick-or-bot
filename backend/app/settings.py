# 환경변수(MOCK, ROBOT_CONFIG, ADMIN_ID/PASSWORD)와 경로 상수, 로봇 설정 YAML(config/robot*.yaml) 로드.

import os
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BACKEND_DIR / "config"
STATIC_DIR = Path(__file__).resolve().parent / "static"

MOCK = os.environ.get("MOCK", "0") == "1"

# 리플레이 기록(판 하나 = 파일 하나). REPLAY_LOG=0이면 끈다(기본 켬). 파일은 TOB_REPLAY_DIR(기본 backend/data/replays)에 둔다.
REPLAY_LOG = os.environ.get("REPLAY_LOG", "1") != "0"
REPLAY_DIR = Path(os.environ.get("TOB_REPLAY_DIR", BACKEND_DIR / "data" / "replays"))

# 로봇 설정 파일: 실물 robot.yaml(기본), Gazebo는 ROBOT_CONFIG=robot_sim.yaml
ROBOT_CONFIG = os.environ.get("ROBOT_CONFIG", "robot.yaml")
with open(CONFIG_DIR / ROBOT_CONFIG, encoding="utf-8") as f:
    ROBOT = yaml.safe_load(f)

# 관리자 DB(data/admin.db)가 비어 있을 때 넣는 기본 계정. 운영 환경에서는 반드시 환경변수로 바꾼다
ADMIN_ID = os.environ.get("ADMIN_ID", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "1234")
