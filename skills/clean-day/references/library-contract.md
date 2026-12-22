# Library 실행 계약

목차: [역할](#역할) · [실제 메타데이터](#실제-메타데이터) · [계획과 봉인](#계획과-봉인) · [실행 직전 스냅샷](#실행-직전-스냅샷) · [실행과 결과](#실행과-결과) · [복구](#복구) · [한계](#한계)

## 역할

`scripts/library_plan.py`는 정규화된 실제 메타데이터와 계획을 검증해 Library 도구의 이동 요청을 만든다.
Python은 네트워크 요청·로그인·Library 변경을 하지 않는다. 출력된 요청은 에이전트가 현재 연결된 Library 도구에 전달한다.
로컬 `bag.py`의 파일 이동으로 Library 원본을 정리했다고 보고하지 않는다.
반드시 먼저 [Library 작업 절차](library-workflow.md)와 현재 Library 기능의 관리 지침을 읽는다.

## 실제 메타데이터

일반 소유 폴더의 `list`와 native `read` 결과에서 값을 그대로 가져온다.

| 정규화 필드 | 실제 근거 |
|---|---|
| `library_file_id` | 반환된 안정적인 Library 파일 ID |
| `file_id` | 현재 콘텐츠를 가리키는 backing 파일 ID. 반드시 필요 |
| `name` | 반환된 실제 파일명 |
| `version` | 실제 숫자 버전이 확인될 때만 정수(0 포함), 없으면 null |
| 폴더 `{id,path}` | 부모 폴더 목록·생성 응답의 ID와 정규 경로. 최상위는 `{id:null,path:"/"}` |
| `provider` | native read의 `file_provider`가 native인 경우 `native` |
| `access_basis` | 공유받은 목록이 아닌 일반 소유 Library 목록이면 `owned_library_listing` |
| `is_shared` | 공유받은 항목 표시. 소유 목록의 비공유 항목은 false로 정규화; 불명확하면 중단 |
| `provenance` | 어떤 실제 목록·read 응답을 사용했는지 짧게 기록 |

이는 에이전트의 출처 기반 정규화이며, 서비스가 반환하지 않은 `can_move` 권한을 만들어내는 절차가 아니다.
공유받은 폴더, 외부 드라이브 연결 항목, Site, Deep Research 보고서는 이 경로에서 제외한다. 예전 형식의 보호된 연구 보고서도 현재 Library 관리 지침으로 식별하며 일반 other 자료로 정규화하지 않는다.
현재 API는 소유권·버전·권한 정보를 모두 노출하지 않을 수 있다. 소유 범위나 native 여부가 불명확하면 이동하지 않는다.
숫자 버전을 얻기 위해 원본을 교체하거나 `restore_version`을 호출하지 않는다.

## 계획과 봉인

아래는 구조 설명이다. 꺾쇠 자리에는 실제 응답 값을 넣는다. 예시 ID를 실제 호출에 사용하지 않는다.

```json
{
  "schema_version": 1,
  "run_id": "run-001",
  "bag_root": "/_cleanup-bags/run-001",
  "entries": [{
    "library_file_id": "<실제 Library ID>",
    "name": "report (1).md",
    "version": null,
    "file_id": "<실제 backing 파일 ID>",
    "source_folder": {"id": "<원래 부모 ID>", "path": "/docs"},
    "destination_folder": {"id": "<실제 봉투 폴더 ID>", "path": "/_cleanup-bags/run-001/trash/docs"},
    "bag": "trash",
    "read_status": "full",
    "reason": "report.md와 내용이 같은 사본이라 고유 정보가 없음",
    "evidence": ["두 파일의 본문 전체를 대조함"],
    "retained": {"library_file_id": "<남기는 파일의 Library ID>", "file_id": "<남기는 파일의 backing 파일 ID>", "version": null}
  }]
}
```

봉투에는 원래 부모의 전체 Library 경로를 붙여 동명 파일의 경로를 구분한다.
같은 부모 아래에 같은 이름이 여러 개이면 기존 이름을 자동 변경하지 말고 보류한다.
`retained`는 실제 보존 파일의 Library ID·현재 backing ID·숫자 버전(없으면 null)이며 로컬 계획의 `retained_at`에 해당한다. `merge`에는 반드시, `archive`·`trash`에는 남기는 사본이 있을 때 적는다.
보존 파일은 이미 저장·검수됐고, 정리 봉투 밖에 있으며, 원본 이동 목록에 포함되지 않아야 한다. 원본을 덮어쓰지 않는다.
`sha256`은 선택 필드다. 계획에 넣었으면 스냅샷의 같은 파일에도 지금 잰 값을 넣는다. 빠지면 내용이 바뀐 것으로 보고 거부된다.

```sh
python3 "<skill_dir>/scripts/library_plan.py" --seal plan.json --out manifest.json
```

결과는 `schema_version`, `backend: "chatgpt_library"`, `plan`, `plan_sha256`를 담는다.
사용자가 승인한 계획과 동일한지 확인하고 **manifest를 실제 Library 파일로 저장한 뒤** 성공 영수증의 Library ID·backing ID를 보존한다.
manifest는 이동 대상으로 삼지 않는다. manifest의 체크섬은 전자서명이나 사용자 승인 인증이 아니다.

## 실행 직전 스냅샷

`schema_version:1`, UTC ISO `captured_at`, `manifest_receipt`, `uncertain_file_ids`, `files`, `folders`를 포함한다.
`manifest_receipt`는 실제 저장 성공 응답의 `library_file_id`, `file_id`와 봉인된 `plan_sha256`를 담는다.
`files`에는 계획의 파일과 `retained` 파일만, `folders`에는 그 파일들이 지금 있는 폴더와 계획의 원래·목적지 폴더를 적는다. 그 밖의 파일은 폴더의 `children`에만 적는다. 옮기지 않는 보호 파일이라도 `files`에 있으면 전체가 거부된다.
파일은 위 정규화 필드와 현재 `parent:{id,path}`, `artifact_type`을 포함한다. `artifact_type`은 `other`(일반 문서)·`report`·`sheet`·`slides`·`image`·`image_gen` 중 하나이고, 그 밖의 값은 보호 항목으로 거부된다.
폴더는 `id`, `path`, `access_basis`, `is_shared`, `listing_complete`, `children`을 포함한다.
children은 직접 자식의 `kind`, `name`과 ID(파일은 `library_file_id`, 폴더는 `id`)를 기록한다.
모든 페이지를 읽고 `next_cursor`가 끝난 경우에만 `listing_complete:true`를 적는다.
불확실한 변경 결과가 있으면 해당 ID를 `uncertain_file_ids`에 남기고 새 이동 요청을 생성하지 않는다.
메타데이터의 누락을 성공·빈 폴더·미변경으로 해석하지 않는다.

```sh
python3 "<skill_dir>/scripts/library_plan.py" --plan manifest.json --snapshot snapshot.json --direction apply --out operations-001.json
```

helper는 현재 원본 ID·콘텐츠 식별자·이름·위치, 폴더 동일성, 목적지 이름 충돌, 보존 파일, 스냅샷 신선도를 확인한다.
`captured_at`에서 5분이 지난 스냅샷은 거부되므로 새 목록으로 갱신한다. 승인받은 계획의 내용이 변하면 해당 변경만 다시 확인한다.

## 실행과 결과

출력의 `requests`는 파일별 `library_file_id`와 단일 move가 들어 있는 `operations`를 담는다.
에이전트는 한 번에 요청 하나만 현재 `manage_library` 도구로 보낸다.
호출 직전에 해당 파일과 양쪽 폴더를 다시 확인한다. 앞선 이동으로 상태가 바뀌었으면 스냅샷과 요청 파일을 새 이름으로 다시 만든다(기존 출력 파일은 덮어쓰지 않는다).
`skipped`는 이미 기대 위치에 있는 항목이며 재이동하지 않는다.

도구의 최상위 성공만으로 완료 처리하지 않는다. `results[]`의 상태와 반환된 실제 ID·경로를 확인한다.
성공 후 새 목록에서 같은 Library ID·backing ID·파일명·기대 위치인지 검증하고 결과 영수증을 별도 Library 파일로 저장한다. 목록 반영이 늦으면 성공·검증 대기로 기록하고 읽기 전용으로 최대 3회 확인한다. 확인 전에는 다음 변경이나 같은 이동의 재실행을 하지 않는다.
영수증 저장이 실패하거나 결과가 불확실하면 다음 이동을 멈춘다.
오류를 우회하려고 다른 ID, 파일명, 경로, 삭제·재업로드를 사용하지 않는다.
타임아웃은 실패가 확정된 것이 아니다. 재호출하지 말고 읽기 전용 조회로 상태를 보고한다.
성공 항목은 재시도하지 않는다. 확인된 실패도 현재 관리 도구의 재시도 지침을 따른다.

## 복구

Library에 저장된 manifest를 읽고 같은 방식으로 현재 상태를 조회한다.

```sh
python3 "<skill_dir>/scripts/library_plan.py" --plan manifest.json --snapshot snapshot.json --direction restore --out restore-operations-001.json
```

복구 요청도 같은 파일 ID의 move이며 목적지는 원래 부모 ID다. 원래 최상위 파일은 폴더 경로 `/`를 사용한다.
이미 원래 위치인 항목은 아무 작업도 하지 않는다.
원래 부모가 없어졌거나 새로 만들어져 ID가 달라졌으면 경로가 같아도 복구하지 않는다.
이름 충돌·콘텐츠 변경·다른 위치로의 이동·공유 상태 변경이 한 항목에라도 있으면 helper는 요청을 만들지 않는다. 그 항목은 보류하고, 나머지는 [작업 절차의 원복](library-workflow.md#원복) 6번대로 되돌린다.
사용자에게 실제 충돌을 보여 주고 필요한 선택만 받는다. 복구를 위해 다른 파일을 덮어쓰거나 삭제하지 않는다.
새 통합 문서와 감사 기록은 자동 삭제하지 않는다. 복구는 위치 복구이며 과거 내용 버전 복구가 아니다.

## 한계

정규화 JSON에 적힌 소유·독해·승인·저장 완료 주장의 진실성은 에이전트가 실제 도구 응답으로 보증해야 한다.
이 helper는 OAuth 연결이나 새 권한을 만들지 않는다. Library 연결 도구가 없는 환경에서는 이 경로를 실행하지 않는다.
현재 move API에는 조건부 버전 일치 옵션이나 여러 파일의 원자적 트랜잭션이 없다.
이동 전후 검증은 동시 편집을 탐지하지만 모든 경쟁 상황을 원천 차단하지 못한다. 정리 중 같은 자료의 편집·동기화를 멈춘다.
실제 환경에서 확인한 범위만 성공으로 보고하고, 자동 테스트의 모의 응답을 실제 Library 실행 검증으로 표현하지 않는다.
