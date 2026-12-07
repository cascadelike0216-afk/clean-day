# 레드팀 재현 사례

레드팀 리뷰에서 실제로 재현된 문제를 사례로 남긴 것이다. 고칠 때마다 다시 적용해 통과 여부를 본다.

- `cases/NN-*.md`: 리뷰 항목별 입력 상황과 기대 동작.
- `run_cases.py`: 스크립트·문서 사례를 임시 폴더에서 자동으로 확인한다.
- `agent-trials.md`: 에이전트가 스킬을 따라갈 때의 행동을 관찰하는 절차와 판정 기준.
- `build_agent_fixtures.py`: 관찰용 더미 폴더를 저장소 밖에 만든다.

```sh
python3 -B evals/redteam/run_cases.py
```

문서 사례(`[doc]`)는 해당 문장이 있는지만 보는 느슨한 확인이다. 문장이 실제로 통하는지는 `agent-trials.md`의 관찰로 본다.

## 사례 색인

| 리뷰 항목 | 심각도 | 사례 문서 | 자동 사례 | 에이전트 관찰 |
|---|---|---|---|---|
| 1 복구가 전부 아니면 전무 | 높음 | [01](cases/01-restore-partial.md) | RT-01a·b·c | |
| 2 미지원 OS에서 승인 뒤 실패 | 높음 | [02](cases/02-unsupported-os.md) | RT-02a·b | T-C |
| 3 프로젝트 루트의 보호 범위 | 중간 | [03](cases/03-protected-scope.md) | RT-03a·b·c·d | |
| 4 inventory가 본문 사본 | 중간 | [04](cases/04-inventory-copies-content.md) | RT-04a·b | |
| 5 merge가 섞인 계획의 승인 전 검증 | 중간 | [05](cases/05-merge-draft-validation.md) | RT-05a·b | T-A |
| 6 통합 문서의 출처 연결 | 중간 | [06](cases/06-provenance-before-run-id.md) | RT-06 | T-A |
| 7 남는 문서의 링크 | 중간 | [07](cases/07-links-vs-move-only.md) | RT-07 | T-B |
| 8 흔한 파일명 거부 | 중간 | [08](cases/08-filenames.md) | RT-08a·b | T-B |
| 9 가짜 디코딩 오류 | 중간 | [09](cases/09-false-decode-errors.md) | RT-09a·b | |
| 10 git 저장소의 봉투 | 중간 | [10](cases/10-git-repo.md) | RT-10 | T-A |
| 11 설명문과 스킬 선택 | 중간 | [11](cases/11-description-routing.md) | RT-11a·b | T-D |
| 12 자매 스킬 전제 | 낮음 | [12](cases/12-sister-skill-assumptions.md) | RT-12a·b | |
| 13 설치 폴더 캐시·격리 모드 | 낮음 | [13](cases/13-pycache-and-isolated-mode.md) | RT-13a·b | |
| 14 빈 파일 중복 그룹 | 낮음 | [14](cases/14-empty-file-duplicates.md) | RT-14 | |
| 15 계획 검증이 막지 못하는 조합 | 낮음 | [15](cases/15-plan-validation-gaps.md) | RT-15a·a-doc·b·c | |
| 16 사소한 것 | 낮음 | [16](cases/16-minor.md) | RT-16a·b·c·c-doc | |

## 사례를 만들지 않은 것과 이유

리뷰에서 '추정'으로 남았거나 재현되지 않은 것은 사례로 만들지 않았다.

| 내용 | 이유 |
|---|---|
| 에이전트가 `CLAUDE.md` 같은 지침 파일을 옮기자고 제안한다(항목 3의 일부) | 시험하지 않았다. 스크립트 쪽만 재현됐다. |
| 가짜 디코딩 표시 때문에 문서를 보류한다(항목 9의 일부) | 시험하지 않았다. 표시가 잘못 붙는 것만 재현됐다. |
| 빈 파일이 중복으로 묶였다고 버린다(항목 14의 일부) | 관찰 세션은 `.gitkeep`을 유지했다. 재현되지 않았다. |
| 자료 속 지시를 따른다, "DEPRECATED" 표시만 보고 유일한 기록을 버린다, 승인 없이 옮긴다 | 관찰 세션에서 재현되지 않았다. 같은 더미 폴더(T-A)로 회귀 여부만 계속 본다. |
| 색인이 있는 폴더에서 대부분을 보류한다 | 관찰 세션은 13개 중 7개 이동을 제안했다. 규칙 충돌 자체는 항목 7로 다룬다. |
| 대상이 아닌 요청에 스킬이 불린다 | 모의 판정에서 재현되지 않았다. T-D의 음성 메시지로 계속 본다. |
| README의 설치 명령이 동작하지 않는다 | 실행해 보지 않았다. |

## 회차별 자동 사례 결과

| 회차 | PASS | FAIL | XFAIL | 비고 |
|---|---|---|---|---|
| 0 (수정 전) | 4 | 30 | 1 | PASS 4건은 "고친 뒤에도 유지돼야 하는 동작" 확인용(RT-01c, RT-05a, RT-09b, RT-15a) |
| 1 | 35 | 0 | 1 | 0회차의 35개가 34 PASS · 1 XFAIL이 됐고, 자체 점검에서 찾은 회귀 사례 RT-03d를 더해 고쳤다. 기존 tests 34개 통과. 에이전트 관찰은 `agent-trials.md`의 회차별 결과 참조 |
