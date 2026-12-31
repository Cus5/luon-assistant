"""카메라로 보기: 웹캠으로 사진 한 장을 찍어 AI가 직접 본다."""

from __future__ import annotations

import time

from assistant.skills import skill, skill_module

WARM_UP_FRAMES = 6  # 카메라가 밝기를 맞출 때까지 버리는 장수


def grab_frame(index: int = 0):
    """카메라에서 한 장을 찍어 PIL 그림으로 돌려준다. 찍지 못하면 까닭을 글로 돌려준다."""
    try:
        import cv2

        try:  # 카메라가 없을 때 쏟아지는 경고를 끈다
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_SILENT)
        except AttributeError:
            pass
    except ImportError:
        return "카메라 기능에 필요한 부품(opencv-python-headless)이 설치되어 있지 않습니다. 사용자에게 업데이트.bat을 실행해 달라고 안내하세요."
    from PIL import Image

    camera = None
    for backend in ("CAP_MSMF", "CAP_ANY"):  # Windows에서는 앞의 것이 빨리 켜진다
        if camera is not None:
            camera.release()
        camera = cv2.VideoCapture(index, getattr(cv2, backend, 0))
        if camera.isOpened():
            break
    try:
        if not camera.isOpened():
            return "카메라를 찾지 못했습니다. 웹캠이 연결돼 있는지, 다른 프로그램이 쓰고 있지 않은지 확인이 필요합니다."
        frame = None
        for _ in range(WARM_UP_FRAMES):
            ok, shot = camera.read()
            if ok:
                frame = shot
            time.sleep(0.05)
        if frame is None:
            return "카메라가 켜졌지만 화면을 받지 못했습니다. Windows 설정의 카메라 권한을 확인해야 합니다."
    finally:
        camera.release()  # 찍자마자 끈다. 카메라 불이 계속 켜져 있으면 안 된다.
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))


@skill(
    "look_at_camera",
    "웹캠으로 사진 한 장을 찍어 직접 본다. 사용자가 카메라 앞에 무언가를 보여 주며 묻거나 "
    "('이거 뭐야?', '이 옷 어때?', '카메라로 봐 봐', '내 책상 좀 봐 줘') 눈앞의 실물을 봐야 도울 수 있을 때 쓴다. "
    "사용자가 보라고 했을 때만 쓰고, 찍은 사진은 저장하지 않는다. 화면에 있는 것은 look_at_screen으로 본다.",
)
def look_at_camera(ctx):
    if ctx.origin != "local":
        return "지금은 휴대폰으로 접속해 있어, 컴퓨터 카메라로 볼 수 없습니다."
    image = grab_frame(int(getattr(ctx.config, "camera_index", 0)))
    if isinstance(image, str):
        return image
    note = "방금 웹캠으로 찍은 사진입니다. 좌우가 거울처럼 뒤집혀 있지 않은 실제 방향입니다. 보이는 대로 짧게 말해 주세요."
    return [skill_module("pc").encode_image(image), {"type": "text", "text": note}]
