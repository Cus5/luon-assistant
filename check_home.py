"""스마트싱스 연결이 되는지 확인하는 작은 도구.

'스마트홈-확인.bat'을 더블클릭하면 실행된다. .env의 SMARTTHINGS_TOKEN으로 스마트싱스에 접속해
토큰이 되는지, 유료 플랜이 필요한지, 어떤 기기와 모드를 조종할 수 있는지 보여 준다.
(이 파일은 비밀번호를 화면에 띄우지 않는다. 기기 이름만 보여 준다.)
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from assistant import smartthings
from assistant.config import load_env


def main() -> None:
    load_env()
    token = os.environ.get("SMARTTHINGS_TOKEN", "").strip()
    if not token:
        print("아직 토큰이 없습니다.")
        print("1) https://account.smartthings.com/tokens 에서 토큰을 만드세요.")
        print("   (기기 Devices 와 장면 Scenes 의 보기·실행 권한을 켜서 만듭니다.)")
        print("2) .env 파일을 열어 SMARTTHINGS_TOKEN= 뒤에 붙여넣고 저장한 뒤 다시 실행하세요.")
        return

    client = smartthings.SmartThings(token)
    try:
        devices = client.devices()
    except smartthings.SmartThingsError as exc:
        print("연결하지 못했습니다:", exc)
        print("\n위 내용을 Claude 에게 보여 주면 다음 방법을 찾아 드립니다.")
        return

    if not devices:
        print("연결은 됐지만, 조종할 수 있는 기기가 없습니다.")
        print("휴대폰 스마트싱스 앱에 기기가 등록돼 있는지 확인해 주세요.")
    else:
        print(f"연결됐습니다! 조종할 수 있는 기기 {len(devices)}개:")
        for item in devices:
            print("  -", item["label"] or "(이름 없는 기기)")

    try:
        scenes = client.scenes()
    except smartthings.SmartThingsError:
        scenes = []
    if scenes:
        print(f"\n미리 만들어 둔 모드 {len(scenes)}개:")
        for scene in scenes:
            print("  -", scene["name"])

    if devices:
        example = devices[0]["label"] or "거실 조명"
        print(f"\n이제 루온에게 \"{example} 켜 줘\" 처럼 말해 보세요.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # 무슨 일이 있어도 창이 바로 닫히지 않게 한다.
        print("예상치 못한 오류:", exc)
    input("\n엔터 키를 누르면 창이 닫힙니다...")
