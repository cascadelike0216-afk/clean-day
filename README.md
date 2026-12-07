# deep-clean · AI 자료 대청소

**만드는 데 1분, 읽는 데 1시간.**

AI가 만든 자료는 빠르게 쌓이지만, 열어보기 전에는 무엇을 남겨야 할지 알기 어렵습니다.
`deep-clean`은 자료를 대신 읽고, 쓸 만한 내용을 건져 두고, 나머지를 덜어내도 되는 이유를 보여 주는 Agent Skill입니다.

지정한 폴더·저장소의 문서와 AI 산출물을 **유지 · 통합 · 보관 · 폐기 후보 · 미검토**로 구분합니다.
먼저 읽기 전용으로 진단하고, 구체적인 계획을 승인받은 뒤 복구 가능한 봉투로 이동합니다.

## 설치

```sh
npx skills add cascadelike0216-afk/deep-clean
```

`gh skill`을 지원하는 GitHub CLI에서도 설치할 수 있습니다.

```sh
gh skill install cascadelike0216-afk/deep-clean deep-clean
```

수동 설치는 [`skills/deep-clean/`](skills/deep-clean) 폴더를 사용하는 에이전트의 스킬 디렉터리에 복사합니다.
예를 들어 프로젝트의 `.claude/skills/deep-clean/`에 두되, 기존 동명 스킬을 덮어쓰지 않습니다.

## 이렇게 요청하세요

> deep-clean: 이 폴더에 AI 자료가 너무 쌓였어요. 실제 내용을 읽고 쓸 만한 정보와 덜어내도 되는 후보를 먼저 보여 주세요. 계획을 승인한 뒤 정리해 주세요.

스킬은 다음 순서로 작업합니다.

1. 범위와 보존 조건을 확인하고 자료 목록을 만듭니다.
2. 내용을 읽고 고유한 정보, 현재 적용 가능성, 다른 자료와의 관계를 판단합니다.
3. 무엇을 어디에 보존할지와 파일 이동 계획을 보여 줍니다.
4. 승인 후 필요한 내용을 새 통합 문서에 회수하고 원문과 대조합니다.
5. 승인한 파일을 봉투로 이동하고, 실제 결과와 복구 명령을 제공합니다.

파일명·수정일·AI 같은 문체만으로 버릴 자료를 정하지 않습니다.
실패한 분석이나 반례도 재현과 재작업 방지에 유용하면 보존합니다.
읽지 못한 PDF·이미지·표와 불확실한 자료는 미검토로 남깁니다.

## 세 가지 분리수거 봉투

| 봉투 | 의미 | 이동 조건 |
|---|---|---|
| `merge/` | 필요한 내용을 통합한 원본 | 실제 통합 결과와 회수 위치 확인 |
| `archive/` | 지금 쓰지 않지만 이력·재현 가치가 있는 자료 | 보존 이유와 복구 위치 기록 |
| `trash/` | 덜어내도 된다고 판단한 후보 | 내용·의존성을 확인하고 사용자 승인 |

봉투 경로는 `<target>/_cleanup-bags/<실행 ID>/<bag>/<원래 상대경로>`입니다.
동명 파일도 원래 상대경로로 구분합니다. 첫 이동 전에 `manifest.json`을 만들고, 파일별 이동 기록을 남깁니다.
**스킬과 스크립트는 영구 삭제나 봉투 비우기를 수행하지 않습니다.**

## 실행과 복구

Python 3.10 이상과 표준 라이브러리만 사용합니다. 별도 `pip install`은 필요하지 않습니다.
아래 예시는 저장소 루트에서 실행하며, `<...>`는 실제 경로로 바꿉니다.
진단·계획 파일은 정리 대상 폴더 **밖**에 둡니다.

```sh
python3 skills/deep-clean/scripts/scan.py <target_dir> --out <outside_dir>/inventory.json
python3 skills/deep-clean/scripts/bag.py --plan <outside_dir>/plan.json --dry-run
# 구체적인 계획 승인 후
python3 skills/deep-clean/scripts/bag.py --plan <outside_dir>/plan.json --apply
python3 skills/deep-clean/scripts/bag.py --restore <bag_run_dir>/manifest.json
```

- `--plan`만 주면 기본 동작은 dry-run입니다.
- 스캔 미리보기는 읽기 우선순위를 정하는 자료입니다. 보존 가치를 자동 판정하지 않습니다.
- 이동 전 원본 해시와 통합 문서의 해시를 확인합니다. 검토 후 바뀐 파일은 이동하지 않습니다.
- 복구할 위치에 새 파일이 있거나 봉투 내용이 변경됐다면 덮어쓰지 않고 중단합니다.
- 복구는 이동한 원본을 되돌립니다. 새 통합 문서를 지우거나 프로젝트 전체를 과거로 되돌리는 기능은 아닙니다.

계획 JSON, 보호 경로, 오류 코드, 중단 후 복구는 [실행 계약](skills/deep-clean/references/cli-contract.md)을 확인합니다.
`--apply` 자체는 사용자 승인 여부를 인증하지 못하므로, 에이전트가 구체적인 계획의 승인을 확인한 뒤 실행해야 합니다.

## 지원 범위

실제 이동은 Linux와 Windows에서 덮어쓰기 없는 이동 기능을 사용할 수 있을 때만 수행합니다.
**자동 실행 검증은 Linux에서 완료했으며 Windows 실행은 미검증입니다.** 다른 OS와 다른 파일시스템으로의 이동은 중단합니다.
정리 중 다른 프로그램의 대상 파일 편집·동기화는 멈춰야 합니다.
디스크 고장이나 적대적인 동시 변경까지 보장하는 백업 제품은 아닙니다.

## 검수

```sh
python3 -B -m unittest discover -s tests -v
```

더미 파일을 이용한 이동·복구 테스트 **34개**를 제공합니다.
한글·동명·바이너리 파일, 보호 경로, 변경된 해시, 충돌, 중단 후 복구, JSON 크기 경계를 검사합니다.

- [검수 기록](evals/validation-report.md)
- [트리거 평가 사례](evals/trigger-evals.json)
- [판단·복구 시나리오](evals/safety-scenarios.md)
- [재발 방지용 AGENTS.md 문구](snippets/agents-md-prevention.md)

테스트 통과는 실제 자료의 의미 분류가 모두 옳다는 뜻이 아닙니다. 본문 검토와 사용자 승인은 별도로 필요합니다.

## 사용 결과

<!-- TBD: 실전 검수 후 실측값 기입 -->

실제 사용자 자료의 정리 개수와 절감률은 아직 측정하지 않았습니다.
실측 시 검토 범위, 유지·각 봉투별 수, 미검토 수, 회수한 정보의 위치를 함께 기록합니다.

## 함께 쓰기

대화와 직접 관련된 자료를 대조해 **compact 전에 불필요한 맥락부터 덜어내고 싶다면** 별도 스킬 [sweep · 그냥청소](https://github.com/cascadelike0216-afk/sweep)를 사용하세요.
두 스킬은 각각 설치해서 사용할 수 있습니다.

MIT 라이선스입니다. [Agent Skills 규격](https://agentskills.io/specification)에 맞춘 `SKILL.md`와 실행 보조 스크립트를 제공합니다.
