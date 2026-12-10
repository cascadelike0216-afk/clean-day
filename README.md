# clean-day · AI 자료 대청소

**만드는 데 1분, 읽는 데 1시간. 날 잡고 쌓인 AI 자료를 읽고, 건질 것만 남기세요.**

AI가 만든 초안·분석·보고서·메모는 며칠만 지나도 폴더 가득 쌓입니다.
그대로 두면 지금 유효한 결정과 낡은 산출물이 뒤섞이고, 그렇다고 파일명이나 날짜만 보고 지웠다가는 유일한 예외 조건·실패 원인·원자료 출처까지 함께 잃기 쉽습니다.

`clean-day(대청소)`는 **날 잡고 쌓인 자료를 정리할 때**, 실제 본문을 대신 읽고 쓸 만한 내용을 건져 둔 뒤 나머지를 덜어내도 되는 근거를 보여 주는 Agent Skill입니다.
지정한 폴더·저장소의 문서를 **유지 · 통합 · 보관 · 폐기 후보 · 미검토**로 구분하며, **읽기 전용 진단 → 사용자 승인 → 복구 가능한 분리수거 봉투 이동** 순서만 따릅니다. **영구 삭제는 절대 수행하지 않습니다.**

## 뒷정리(`clean-after`) · 대청소(`clean-day`) 비교

두 스킬은 청소 시점과 범위가 다르며, 각각 독립적으로 설치해 사용할 수 있습니다.

| 구분 | 뒷정리 (`clean-after`) | 대청소 (`clean-day`) |
|---|---|---|
| **언제 쓰나요?** | 작업 한 덩어리를 마친 뒤, compact·새 채팅 전 | 날 잡고 폴더·저장소에 쌓인 AI 자료를 비울 때 |
| **대상 범위** | 현재 대화와 직접 연결된 소수 파일 | 지정한 폴더·저장소 전체의 초안·보고서·메모 |
| **핵심 산출물** | `[확정]`/`[가설]`/`[무효]` 이어가기 블록 + 제외 장부 | 읽기 전용 진단표 + 회수 통합본 + `_cleanup-bags/` 이동·복구 기록 |
| **파일·대화 변경** | 없음 (읽고 선별만 수행, 적용은 사용자가 직접 실행) | 읽기 전용 진단 후 승인된 파일만 분리수거 봉투로 이동 (영구 삭제 금지) |
| **대표 호출** | "뒷정리해 줘", "compact 전에 버릴 것부터", "clean after" | "자료 대청소하자", "날 잡고 정리해 줘", "clean day" |
| **저장소** | [clean-after · 뒷정리](https://github.com/cascadelike0216-afk/clean-after) | 현재 저장소 (`cascadelike0216-afk/clean-day`) |

## 설치

```sh
npx skills add cascadelike0216-afk/clean-day
```

`gh skill`을 지원하는 GitHub CLI에서도 설치할 수 있습니다.

```sh
gh skill install cascadelike0216-afk/clean-day clean-day
```

수동 설치는 [`skills/clean-day/`](skills/clean-day/) 폴더를 사용하는 에이전트의 스킬 디렉터리에 복사합니다.
예를 들어 프로젝트의 `.claude/skills/clean-day/`에 두되, 기존 동명 스킬을 덮어쓰지 않습니다.

## 이렇게 요청하세요 (한·영 호출 예시)

### 한국어 호출 예시

```text
날 잡고 이 폴더 자료 대청소하자.
쌓인 AI 산출물을 실제 본문까지 읽고 건질 것만 남길 계획과 분리수거 봉투 후보를 먼저 보여 줘.
아직 파일은 옮기지 말고, 내가 계획을 승인한 뒤에 정리해 줘.
```

```text
notes 폴더에 쌓인 보고서와 메모를 읽고 건질 것만 남겨 줘.
유지·통합·보관·폐기 후보로 나눠서 읽기 전용 진단표부터 만들어 줘.
```

### English examples

```text
Time for a clean day in this folder.
Do an AI document declutter: read the actual contents first, salvage unique findings,
and propose a reversible folder cleanup plan before moving anything.
```

```text
Run a read-only audit of the generated reports in docs/, show what should be kept,
merged, archived, or bagged, and wait for my approval before moving files into cleanup bags.
```

### 작업 흐름

스킬은 다음 순서로 작업합니다.

1. 범위와 보존 조건을 확인하고 대상 폴더 밖 경로에 자료 목록을 만듭니다.
2. 본문·표·주석을 읽고 고유한 정보, 현재 적용 가능성, 다른 자료와의 관계를 판단합니다.
3. 무엇을 어디에 보존할지와 파일 이동 계획을 읽기 전용으로 보여 줍니다.
4. 사용자 승인 후 필요한 내용을 새 통합 문서에 회수하고 원문과 대조합니다.
5. 승인한 파일만 분리수거 봉투로 이동하고, 실제 결과와 복구 명령을 제공합니다.

- 파일명·수정일·AI 같은 문체만으로 버릴 자료를 정하지 않습니다.
- 실패한 분석이나 반례도 재현과 재작업 방지에 유용하면 보존합니다.
- 읽지 못한 PDF·이미지·표와 불확실한 자료는 `미검토`로 남기고 이동 계획에서 제외합니다.

단순한 세션 인계, 일반 요약, 신규 문서 작성, 코드 리팩터링에는 자동 발동하지 않습니다.
현재 대화와 직접 관련된 소수 자료의 맥락만 정리하려면 별도 스킬인 **[clean-after · 뒷정리](https://github.com/cascadelike0216-afk/clean-after)**를 사용합니다.

## 세 가지 분리수거 봉투

| 봉투 | 의미 | 이동 조건 |
|---|---|---|
| `merge/` | 필요한 내용을 통합한 원본 | 실제 통합 결과와 회수 위치·해시 확인 |
| `archive/` | 지금 쓰지 않지만 이력·재현 가치가 있는 자료 | 보존 이유와 복구 위치 기록 |
| `trash/` | 덜어내도 된다고 판단한 후보 | 내용·의존성을 확인하고 사용자 승인 |

봉투 경로는 `<target>/_cleanup-bags/<실행 ID>/<bag>/<원래 상대경로>`입니다.
동명 파일도 원래 상대경로로 구분합니다. 첫 이동 전에 `manifest.json`을 만들고, 파일별 이동 기록을 남깁니다.
**스킬과 스크립트는 영구 삭제나 봉투 비우기를 수행하지 않습니다.**

## ChatGPT Work에서 Library 원본 정리

Work에 이 스킬과 Library 연결 기능이 있으면 **저장된 원본 파일**을 직접 정리하고 원래 위치로 복구할 수 있습니다.
새 플러그인이나 API 키를 만들 필요는 없습니다. 사용하는 환경에 Library 도구가 없으면 이 경로는 실행하지 않습니다.

```text
@clean-day Library의 [폴더명]을 읽고 먼저 정리 계획을 보여 주세요.
쓸 만한 내용을 보존하고, 승인한 원본만 복구 가능한 봉투로 이동해 주세요.
```

- 위치를 지정하지 않은 Work 파일 요청은 Library에서 시작합니다. 명시한 로컬·Git 폴더는 기존 Python 경로를 사용합니다.
- 같은 Library 파일 ID와 이름·내용을 유지하며 `merge`, `archive`, `trash`라는 일반 폴더로 옮깁니다.
- 첫 이동 전에 원래 부모와 파일 ID·현재 내용 식별자·목적지를 담은 원복 장부를 Library에 저장합니다.
- 한 파일씩 이동하고 실제 결과를 확인합니다. 응답은 성공했지만 목록 반영이 늦으면 재이동하지 않고 검증을 기다립니다.
- 공유받은 자료, 외부 드라이브 자료, Site, 보호된 Deep Research 보고서는 이 경로의 자동 이동에서 제외합니다.
- 원래 위치에 동명 파일이 생기거나 내용·위치가 바뀌면 덮어쓰지 않고 중단합니다.

복구할 때는 다음처럼 요청합니다.

```text
@clean-day [정리 실행명 또는 manifest 파일]을 기준으로
Library 원본을 원래 폴더로 복구해 주세요.
```

복구는 같은 파일을 원래 위치로 옮기는 기능입니다. 과거 내용 버전으로 되돌리거나 원본을 새 파일로 재업로드하지 않습니다.
새 통합 문서·실행 기록·빈 폴더는 자동으로 삭제하지 않습니다.
Library move에는 여러 파일의 원자적 처리나 조건부 버전 잠금이 없으므로, 정리 중 같은 자료를 다른 곳에서 편집하지 않도록 합니다.

[Library 작업 절차](skills/clean-day/references/library-workflow.md)와 [실행 계약](skills/clean-day/references/library-contract.md)에 상세 기준이 있습니다.

## 실행과 복구

Python 3.10 이상과 표준 라이브러리만 사용합니다. 별도 `pip install`은 필요하지 않습니다.
아래 예시는 저장소 루트에서 실행하며, `<...>`는 실제 경로로 바꿉니다.
진단·계획 파일은 정리 대상 폴더 **밖**에 둡니다.

```sh
python3 skills/clean-day/scripts/scan.py <target_dir> --out <outside_dir>/inventory.json
python3 skills/clean-day/scripts/bag.py --plan <outside_dir>/plan.json --dry-run
# 구체적인 계획 승인 후
python3 skills/clean-day/scripts/bag.py --plan <outside_dir>/plan.json --apply
python3 skills/clean-day/scripts/bag.py --restore <bag_run_dir>/manifest.json
```

- `--plan`만 주면 기본 동작은 dry-run입니다.
- 스캔 미리보기는 읽기 우선순위를 정하는 자료입니다. 보존 가치를 자동 판정하지 않습니다. 문서 확장자의 앞부분 2KB만 담고, 데이터·설정·코드는 본문을 복사하지 않습니다.
- 이름이 `.`으로 시작하는 파일·폴더(`.git`, `.env`, `.claude`, `.github` 등)는 스캔과 이동에서 항상 빠집니다.
- 이동 전 원본 해시와 통합 문서의 해시를 확인합니다. 검토 후 바뀐 파일은 이동하지 않습니다.
- 복구는 실행 단위입니다. 원래 자리에 다른 내용의 파일이 생겼거나 봉투 안 내용이 바뀌었으면 덮어쓰지 않고 중단합니다. 대상 폴더의 이름을 바꾸거나 옮겼다면 원래 경로로 되돌린 뒤 복구합니다. 봉투에서 이미 사라진 파일과 꺼내서 고친 파일은 건너뛰고 결과에 알리며, 나머지는 복구합니다.
- 복구는 이동한 원본을 되돌립니다. 새 통합 문서를 지우거나 프로젝트 전체를 과거로 되돌리는 기능은 아닙니다.

계획 JSON, 보호 경로, 오류 코드, 중단 후 복구는 [실행 계약](skills/clean-day/references/cli-contract.md)을 확인합니다.
`--apply` 자체는 사용자 승인 여부를 인증하지 못하므로, 에이전트가 구체적인 계획의 승인을 확인한 뒤 실행해야 합니다.

## 지원 범위

로컬 파일의 실제 이동은 Linux와 Windows에서 덮어쓰기 없는 이동 기능을 사용할 수 있을 때만 수행합니다.
**자동 실행 검증은 Linux에서 완료했으며 Windows 실행은 미검증입니다.** macOS 등 다른 OS에서는 스캔·진단까지만 되고 이동 계획 검증(dry-run)부터 실패합니다. 이때 파일을 수동으로 옮기지 마세요. 다른 파일시스템으로의 이동도 중단합니다.
git 저장소에서는 옮긴 파일이 git에 삭제로 보이고, `_cleanup-bags/`는 미추적 폴더라 `git clean -fd`에 지워질 수 있습니다.
정리 중 다른 프로그램의 대상 파일 편집·동기화는 멈춰야 합니다.
디스크 고장이나 적대적인 동시 변경까지 보장하는 백업 제품은 아닙니다.

## 검수

```sh
python3 -B -m unittest discover -s tests -v
```

로컬 파일 동작 테스트 **34개**와 Library 계획 검증 테스트 **40개**, 총 **74개**를 제공합니다.
한글·동명·바이너리 파일, 보호 경로, 변경된 해시, 충돌, 중단 후 복구, JSON 크기 경계를 검사합니다.

- [검수 기록](evals/validation-report.md)
- [트리거 평가 사례](evals/trigger-evals.json)
- [판단·복구 시나리오](evals/safety-scenarios.md)
- [레드팀 재현 사례와 실행기](evals/redteam/README.md): `python3 -B evals/redteam/run_cases.py`
- [재발 방지용 AGENTS.md 문구](snippets/agents-md-prevention.md)

테스트 통과는 실제 자료의 의미 분류가 모두 옳다는 뜻이 아닙니다. 본문 검토와 사용자 승인은 별도로 필요합니다.

## 사용 결과

<!-- TBD: 실전 검수 후 실측값 기입 -->

실제 사용자 자료의 정리 개수와 절감률은 아직 측정하지 않았습니다.
실측 시 검토 범위, 유지·각 봉투별 수, 미검토 수, 회수한 정보의 위치를 함께 기록합니다.

## 함께 쓰기

작업 한 덩어리를 마친 뒤 대화와 직접 연결된 자료를 대조해 **compact 전에 불필요한 맥락부터 덜어내고 싶다면** 별도 스킬 **[clean-after · 뒷정리](https://github.com/cascadelike0216-afk/clean-after)**를 사용하세요.
두 스킬은 각각 설치해서 사용할 수 있습니다.

MIT 라이선스입니다. [Agent Skills 규격](https://agentskills.io/specification)에 맞춘 `SKILL.md`와 실행 보조 스크립트를 제공합니다.
