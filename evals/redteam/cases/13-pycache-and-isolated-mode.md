# RT-13 · 설치 폴더 캐시와 격리 모드

- 리뷰 항목 13 (낮음) · 자동 사례 `RT-13a` `RT-13b`

## 입력 상황
- a: 설치된 스킬의 `scan.py`, `bag.py`, `library_plan.py`를 옵션 없이 실행한다.
- b: `python3 -I`(격리 모드)로 실행한다.

## 기대 동작
- a: 스킬 폴더에 `__pycache__`가 생기지 않는다.
- b: 같은 폴더의 `cleanup_common`을 찾아 정상 실행된다.

## 수정 전 관찰
관찰 세션에서 스킬 폴더에 `.pyc`가 생겼다. 격리 모드에서는 `No module named 'cleanup_common'`으로 실패했다.

## 5회차에 바꾼 것 (2026-12-22)
다른 갈래에서 합쳐진 `library_plan.py`에는 이 처리가 빠져 있었다. 다른 두 스크립트와 같은 줄을 넣고, 콘솔 인코딩 처리([사례 19](19-console-encoding.md))도 맞췄다.
