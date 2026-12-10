# RT-20 · UTF-8이 아닌 파일명

- 1회차 뒤 자체 재검토 항목 4 (중간) · 자동 사례 `RT-20`

## 입력 상황
정상 문서 3개가 있는 폴더에, 이름이 EUC-KR 바이트인 파일 1개와 폴더 1개가 섞여 있다(Windows에서 만든 압축 파일을 Linux에서 풀면 생기는 형태).

## 기대 동작
스캔은 그 이름들을 `errors`에 이스케이프 표기로 남기고 건너뛴다. inventory는 만들어지고 정상 문서는 목록에 오른다. 종료 코드는 1(불완전한 목록)이다.

## 수정 전 관찰
`'utf-8' codec can't encode character '\udcc0' ...: surrogates not allowed`로 스캔 전체가 실패했고 inventory가 만들어지지 않았다.
