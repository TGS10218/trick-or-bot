import cv2


def mouse_callback(event, x, y, flags, param):
    if event == cv2.EVENT_LBUTTONDOWN:
        print(f"Clicked pixel: u={x}, v={y}")


def main():
    # USB 카메라 열기
    # 보통 0번이 기본 카메라
    cap = cv2.VideoCapture(2)

    if not cap.isOpened():
        print("카메라를 열 수 없습니다.")
        return

    # 해상도 설정
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    window_name = "USB Camera"
    cv2.namedWindow(window_name)

    # 마우스 콜백 등록
    cv2.setMouseCallback(window_name, mouse_callback)

    while True:
        ret, frame = cap.read()

        if not ret:
            print("카메라 프레임을 읽을 수 없습니다.")
            break

        # 혹시 실제 카메라 출력 해상도가 다를 경우 강제로 640x480 표시
        frame = cv2.resize(frame, (640, 480))

        cv2.imshow(window_name, frame)

        key = cv2.waitKey(1) & 0xFF

        # q 또는 ESC 종료
        if key == ord("q") or key == 27:
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
