# mock 카메라의 펌킨 몸통 래스터라이저가 잘린 경계 상자에서도 영상 스트림을 멈추지 않는지 검사.

"""Exercise the real Pillow rasterizer without running a video or robot thread."""

from PIL import Image, ImageDraw
import pytest

from backend.app.bridge.mock_bridge import _draw_pumpkin_body


@pytest.mark.parametrize('bounds', [
    (0, 5.2, 2.7, 7.2),  # Pillow 12.3 previously raised x1 >= x0 here.
    (5.2, 0, 7.2, 2.7),
    (40.8, 5.2, 43.1, 70.2),
    (5.2, 40.2, 70.2, 42.3),
    (4.4, 2.6, 8.4, 6.6),
    (4.4, 2.6, 64.4, 82.6),
])
def test_small_clipped_and_full_bodies_render_without_stopping_stream(bounds):
    frame = Image.new('RGB', (100, 100))
    _draw_pumpkin_body(ImageDraw.Draw(frame), bounds)
    assert frame.getbbox() is not None
