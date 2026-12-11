# desktop-hands: 손으로 Windows 창 옮기기

노트북 웹캠으로 손을 인식해서, 노트북 화면과 외부 모니터에 걸쳐 실제 창을 옮기고 크기를 바꿉니다.

## 가장 쉬운 방법

`start.bat`을 더블클릭하면 가상환경 만들기, 패키지 설치, 실행까지 한 번에 합니다. 두 번째부터는 바로 실행됩니다.

## 직접 설치 (처음 한 번)

```
cd hand-hud
git pull
cd desktop-hands
conda create -p .env --override-channels -c conda-forge python=3.11 pip
.env\python -m pip install -r requirements.txt
```

## 실행

```
.env\python app.py --dry-run   # 먼저: 창은 그대로 두고 화면 표시만 확인
.env\python app.py             # 실제로 창을 움직임
```

처음 실행하면 손 인식 모델(약 8MB)을 한 번 내려받습니다.

| 동작 | 결과 |
|---|---|
| 엄지·검지로 집기 | 커서 아래 창을 잡아 옮기기 |
| 두 손으로 같은 창 집고 벌리기·모으기 | 창 확대·축소 |
| 창을 집은 채 옆으로 휙 움직이며 놓기 | 옆 모니터로 보내기 |
| 주먹 1초 | 커서 아래 창 최소화 |
| 손바닥 펴고 0.8초 멈춤 | 최대화 / 원래 크기 |

| 단축키 | 기능 |
|---|---|
| Ctrl+Alt+H | 일시정지 / 다시 시작 |
| Ctrl+Alt+M | 손이 가리키는 모니터 바꾸기 |
| Ctrl+Alt+Q | 종료 |

옵션: `--monitor 1`(손이 가리킬 모니터, 왼쪽부터 1, 2), `--span`(두 모니터 전체를 한 번에 가리킴), `--camera 1`(다른 카메라), `--no-preview`(카메라 미리보기 숨김)

## 참고

- 기본값으로 손은 외부 모니터 하나를 가리킵니다. 노트북 화면으로 창을 보낼 때는 "던지기"를 쓰거나 Ctrl+Alt+M으로 바꿉니다.
- 관리자 권한으로 실행된 창은 Windows 보안 때문에 옮길 수 없습니다.
- 마우스와 키보드는 건드리지 않고, 창 위치와 크기만 바꿉니다.
- Anaconda 기본 파이썬으로 만든 venv에서는 Anaconda의 오래된 MSVC 런타임 DLL 때문에 PyQt6가 "DLL load failed"로 실패할 수 있습니다. 그래서 conda-forge 파이썬으로 별도 환경(.env)을 만듭니다.
- `python test_engine.py`: 제스처 판단 로직 테스트(카메라 없이 실행 가능)
