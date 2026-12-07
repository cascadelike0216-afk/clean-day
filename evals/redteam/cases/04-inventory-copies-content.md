# RT-04 · inventory가 본문 사본이 되는 문제

- 리뷰 항목 4 (중간) · 자동 사례 `RT-04a` `RT-04b`

## 입력 상황
- a: `config/service-account.json`, `config/secrets.yaml`에 비밀 값이 든 폴더를 스캔한다.
- b: 약 27KB짜리 문서 300개(8MB)를 스캔한다.

## 기대 동작
- a: 설정·코드·데이터 파일은 크기와 해시만 기록하고 본문은 inventory에 넣지 않는다.
- b: inventory는 읽을 순서를 정할 만큼의 앞부분만 담는다(1.5MB 이하).

## 수정 전 관찰
비밀 문자열이 inventory에 그대로 들어갔고, 8.3MB 폴더의 inventory가 7.7MB였다.
