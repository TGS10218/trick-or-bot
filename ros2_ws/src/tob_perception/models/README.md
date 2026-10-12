# 탐지 모델
펌킨 탐지에 사용할 학습 모델을 보관하는 폴더입니다.
사용할 모델 경로는 config/detectors.yaml에 설정합니다.

`setup.py`는 이 폴더의 `.pt` 파일을 `share/tob_perception/models`에 설치합니다.
`model_path: models/yolo11n_boo.pt`처럼 패키지 share 디렉터리 기준 상대 경로를 지정하거나 외부 모델의 절대 경로를 지정할 수 있습니다.
노드 실행 시 `--ros-args --params-file <detectors.yaml 경로>`로 설정을 적용합니다. `model_path`를 지정하지 않으면 시작을 중단합니다.

## 사용하는 모델

### boo.pt

- Boo (추격 로봇)이 Pumpkin (플레이어 로봇)을 탐지하는데 사용할 pt 파일입니다. 
- yolov8n v2_lr 학습을 통해 산출된 모델입니다.
- 기준 브랜치 : feature/detection-training
- 모델 실험 결과 : detecion/docs/amr_v2.md

### web_cam.pt

- cctv 구역에서 Web Cam이 Pumpkin (플레이어 로봇)을 탐지하는데 사용할 pt 파일입니다.
- yolov8n v2_lr 학습된 모델 기반 fine-tuning을 통해 산출된 모델입니다.
- 기준 브랜치 : feature/detection-training
- 모델 실험 결과 : detection/docs/web_cam_v1.md

### past 모델

#### yolo11n_boo.pt, yolov8n_boo.pt

- Boo (추격 로봇)이 Pumpkin (플레이어 로봇)을 탐지하는데 사용하는 pt 파일입니다.
- 최종 모델 선정을 위한 실물 테스트 용 비교 모델
- 기준 브랜치 : feature/detection-training
- 모델 실험 결과 : detecion/docs/real_test.md