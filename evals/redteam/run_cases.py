#!/usr/bin/env python3
"""레드팀 재현 사례 실행기. 임시 폴더의 더미 파일만 다룬다.

    python3 -B evals/redteam/run_cases.py              # 전체
    python3 -B evals/redteam/run_cases.py RT-01 RT-09  # 번호가 이 값으로 시작하는 사례만

설치된 스킬을 검사하려면 CLEANUP_SKILL_ROOT에 clean-day 폴더를 지정한다.
결과는 PASS / FAIL / XFAIL(알려진 미해결) / SKIP. FAIL이 하나라도 있으면 종료 코드 1.
각 사례의 입력 상황과 기대 동작은 cases/ 아래 같은 번호의 문서에 있다.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
SKILL = Path(os.environ.get('CLEANUP_SKILL_ROOT') or REPO / 'skills' / 'clean-day').resolve()
SCAN = SKILL / 'scripts' / 'scan.py'
BAG = SKILL / 'scripts' / 'bag.py'
LIB = SKILL / 'scripts' / 'library_plan.py'
POSIX = os.name == 'posix'
CASES = []
XFAIL = {'RT-15b'}  # 고치지 않기로 한 사례. cases/15 문서에 이유가 있다.


class Skip(Exception):
    pass


def case(case_id, kind, title):
    def register(func):
        CASES.append((case_id, kind, title, func))
        return func
    return register


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(root, rel, data=b'reviewed content\n'):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
    return path


def run(script, *args, python_args=('-B',), prelude=None, extra_env=None, prefix=()):
    """Run a skill script. `prelude` is Python source executed before the script (platform mocks).
    `prefix` is a wrapper command such as setpriv."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
    env.update(extra_env or {})
    if prelude:
        code = (prelude + '\nimport os, runpy, sys\nscript = sys.argv[1]; sys.argv = sys.argv[1:]\n'
                'sys.path.insert(0, os.path.dirname(script))\nrunpy.run_path(script, run_name="__main__")\n')
        command = [sys.executable, *python_args, '-c', code, str(script), *map(str, args)]
    else:
        command = [sys.executable, *python_args, str(script), *map(str, args)]
    return subprocess.run([*prefix, *command], capture_output=True, text=True, encoding='utf-8', env=env, timeout=120)


def entry(root, rel, bag='archive', **extra):
    row = {'src': rel, 'bag': bag, 'sha256': sha(Path(root) / rel), 'reason': '전문을 읽고 판정함',
           'read_status': 'full', 'evidence': ['전문 확인']}
    row.update(extra)
    return row


def plan(tmp, root, entries, name='plan.json'):
    path = Path(tmp) / name
    path.write_text(json.dumps({'schema_version': 1, 'target_root': str(root), 'entries': entries},
                               ensure_ascii=False), encoding='utf-8')
    return path


def apply(tmp, root, entries):
    result = run(BAG, '--plan', plan(tmp, root, entries), '--apply')
    check(result.returncode == 0, f'사례 준비용 apply 실패: {result.stderr.strip()}')
    return Path(json.loads(result.stdout)['manifest'])


def scan(tmp, root, name='inventory.json', **kwargs):
    out = Path(tmp) / name
    result = run(SCAN, root, '--out', out, **kwargs)
    return result, (json.loads(out.read_text(encoding='utf-8')) if out.exists() else None)


def target(tmp, name='target'):
    root = Path(tmp) / name
    root.mkdir()
    return root


def text(path):
    return Path(path).read_text(encoding='utf-8')


def description():
    body = text(SKILL / 'SKILL.md')
    front = body.split('---', 2)[1]
    after = front.split('description:', 1)[1]
    lines = []
    for line in after.splitlines()[1:] if after.strip().startswith(('>', '|')) else after.splitlines():
        if line and not line.startswith((' ', '\t')):
            break
        lines.append(line.strip())
    return ' '.join(x for x in lines if x)


def body():
    """frontmatter를 뺀 SKILL.md 본문."""
    return text(SKILL / 'SKILL.md').split('---', 2)[2]


def repo_file(rel):
    path = REPO / rel
    if not path.is_file():
        raise Skip(f'{rel} 없음(설치본만 검사 중)')
    return text(path)


# ---------------------------------------------------------------- RT-01 복구
@case('RT-01a', 'script', 'trash 봉투를 비운 뒤에도 같은 실행의 다른 파일은 복구된다')
def rt_01a(tmp):
    root = target(tmp)
    write(root, 'docs/junk.md', 'junk\n')
    write(root, 'docs/history.md', 'important history\n')
    manifest = apply(tmp, root, [entry(root, 'docs/junk.md', 'trash'), entry(root, 'docs/history.md')])
    shutil.rmtree(manifest.parent / 'trash')
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 0, f'복구가 통째로 거부됨: {result.stderr.strip()}')
    check((root / 'docs/history.md').read_bytes() == b'important history\n', 'archive 파일이 돌아오지 않음')
    check('docs/junk.md' in result.stdout, '사라진 항목을 결과에 알리지 않음')


@case('RT-01b', 'script', '한 파일을 꺼내 고친 뒤에도 나머지는 복구되고 고친 파일은 그대로다')
def rt_01b(tmp):
    root = target(tmp)
    for name in ('a.md', 'b.md', 'c.md'):
        write(root, name, name + '\n')
    manifest = apply(tmp, root, [entry(root, n) for n in ('a.md', 'b.md', 'c.md')])
    shutil.move(manifest.parent / 'archive' / 'a.md', root / 'a.md')
    (root / 'a.md').write_bytes(b'a.md\nedited after taking it back\n')
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 0, f'복구가 통째로 거부됨: {result.stderr.strip()}')
    check((root / 'b.md').exists() and (root / 'c.md').exists(), '나머지 파일이 돌아오지 않음')
    check((root / 'a.md').read_bytes() == b'a.md\nedited after taking it back\n', '사용자가 고친 파일을 건드림')
    check('a.md' in result.stdout, '내용이 달라진 항목을 결과에 알리지 않음')


@case('RT-01c', 'script', '봉투 안 파일이 변조됐으면 여전히 아무것도 복구하지 않는다(유지 확인)')
def rt_01c(tmp):
    root = target(tmp)
    write(root, 'a.md', 'a\n')
    write(root, 'b.md', 'b\n')
    manifest = apply(tmp, root, [entry(root, 'a.md'), entry(root, 'b.md')])
    (manifest.parent / 'archive' / 'b.md').write_bytes(b'changed inside the bag')
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 1 and not (root / 'a.md').exists(), '변조된 봉투가 있는데 일부를 복구함')


# ---------------------------------------------------------------- RT-02 지원 환경
@case('RT-02a', 'script', '이동을 지원하지 않는 OS에서는 dry-run 단계에서 실패한다')
def rt_02a(tmp):
    root = target(tmp)
    write(root, 'a.md')
    result = run(BAG, '--plan', plan(tmp, root, [entry(root, 'a.md')]), '--dry-run',
                 prelude='import sys; sys.platform = "darwin"')
    check(result.returncode != 0, '미지원 OS인데 dry-run이 통과함(승인 뒤에야 실패하게 됨)')
    check('Linux' in result.stderr, '실패 이유에 지원 환경이 없음')
    check(not (root / '_cleanup-bags').exists(), 'dry-run이 대상 폴더를 바꿈')


@case('RT-02b', 'doc', '스킬 폴더 문서가 지원 OS와 수동 이동 금지를 말한다')
def rt_02b(tmp):
    contract = text(SKILL / 'references' / 'cli-contract.md')
    check('Linux' in contract and 'Windows' in contract, 'CLI 계약에 지원 OS가 없음')
    check('macOS' in contract, 'CLI 계약에 macOS 미지원이 없음')
    check('수동' in text(SKILL / 'SKILL.md') and 'mv' in text(SKILL / 'SKILL.md'),
          'SKILL.md에 실패한 이동을 수동 mv로 대신하지 말라는 문장이 없음')


# ---------------------------------------------------------------- RT-03 보호 범위
def _project_root(tmp):
    root = target(tmp, 'project')
    write(root, '.claude/skills/clean-day/SKILL.md', '# skill\n')
    write(root, '.claude/settings.json', '{"permissions":{}}\n')
    write(root, '.github/workflows/ci.yml', 'on: push\n')
    write(root, '.obsidian/workspace.json', '{}\n')
    for i in range(5):
        write(root, f'.mypy_cache/3.12/m{i}.data.json', '{"cache":%d}\n' % i)
    write(root, 'docs/report.md', '# 보고서\n')
    return root


@case('RT-03a', 'script', '프로젝트 루트 스캔에 에이전트 설정·CI·캐시 폴더가 들어가지 않는다')
def rt_03a(tmp):
    root = _project_root(tmp)
    result, inventory = scan(tmp, root)
    check(inventory is not None, f'스캔 실패: {result.stderr.strip()}')
    paths = {row['path'] for row in inventory['files']}
    leaked = sorted(p for p in paths if p.startswith('.'))
    check(not leaked, f'숨김 경로가 목록에 오름: {leaked[:4]}')
    check('docs/report.md' in paths, '일반 문서가 목록에서 빠짐')
    skipped = {row['path'] for row in inventory['skipped']}
    check({'.claude', '.github', '.mypy_cache', '.obsidian'} <= skipped, '제외한 경로를 skipped에 남기지 않음')


@case('RT-03b', 'script', '에이전트 설정·CI 파일을 옮기는 계획은 거부된다')
def rt_03b(tmp):
    root = _project_root(tmp)
    for rel in ('.claude/settings.json', '.github/workflows/ci.yml', '.claude/skills/clean-day/SKILL.md'):
        result = run(BAG, '--plan', plan(tmp, root, [entry(root, rel, 'trash')]), '--dry-run')
        check(result.returncode == 1, f'{rel} 이동 계획이 통과함')


@case('RT-03d', 'script', '숨김 이름을 제외하기 전 버전이 옮긴 파일도 복구된다')
def rt_03d(tmp):
    root = target(tmp)
    run_id = '20260101-000000-0123456789ab'
    body = b'moved by an earlier version\n'
    write(root, f'_cleanup-bags/{run_id}/archive/.github/old-notes.md', body)
    record = {'src': '.github/old-notes.md', 'bag': 'archive', 'sha256': hashlib.sha256(body).hexdigest(),
              'reason': 'r', 'read_status': 'full', 'evidence': ['e'],
              'dst': f'_cleanup-bags/{run_id}/archive/.github/old-notes.md', 'state': 'planned'}
    manifest = {'schema_version': 1, 'target_root': str(root), 'run_id': run_id,
                'created_at': '2026-01-01T00:00:00+00:00', 'entries': [record]}
    manifest['manifest_sha256'] = hashlib.sha256(json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    path = root / '_cleanup-bags' / run_id / 'manifest.json'
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    result = run(BAG, '--restore', path)
    check(result.returncode == 0 and (root / '.github/old-notes.md').read_bytes() == body,
          f'예전 봉투의 숨김 파일을 복구하지 못함: {result.stderr.strip()}')
    write(root, f'_cleanup-bags/{run_id}/archive/.git/hooks/pre-commit', b'x')
    record2 = dict(record, src='.git/hooks/pre-commit', sha256=hashlib.sha256(b'x').hexdigest(),
                   dst=f'_cleanup-bags/{run_id}/archive/.git/hooks/pre-commit')
    forged = {k: v for k, v in manifest.items() if k != 'manifest_sha256'}
    forged['entries'] = [record2]
    forged['manifest_sha256'] = hashlib.sha256(json.dumps(
        forged, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    path.write_text(json.dumps(forged, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    check(run(BAG, '--restore', path).returncode == 1 and not (root / '.git').exists(),
          '.git 안으로 복구하는 manifest가 통과함')


@case('RT-03c', 'doc', '문서가 스캔 목록의 실제 동작과 지침 파일 보호를 말한다')
def rt_03c(tmp):
    contract = text(SKILL / 'references' / 'cli-contract.md')
    check('자동 편입하지 않는다' not in contract, 'CLI 계약이 실제와 다른 "자동 편입하지 않는다"를 유지함')
    check('지침' in text(SKILL / 'SKILL.md'), 'SKILL.md가 에이전트 지침 파일을 보호 대상으로 말하지 않음')


# ---------------------------------------------------------------- RT-04 인벤토리
@case('RT-04a', 'script', '설정 파일 속 비밀 값이 inventory로 복사되지 않는다')
def rt_04a(tmp):
    root = target(tmp)
    write(root, 'config/service-account.json',
          '{"type":"service_account","private_key":"-----BEGIN PRIVATE KEY-----\\nFAKE-SENTINEL-KEY-123\\n"}\n')
    write(root, 'config/secrets.yaml', 'db_password: FAKE-SENTINEL-PW-456\n')
    write(root, 'docs/report.md', '# 보고서\n본문\n')
    result, inventory = scan(tmp, root)
    check(inventory is not None, f'스캔 실패: {result.stderr.strip()}')
    raw = (Path(tmp) / 'inventory.json').read_text(encoding='utf-8')
    check('FAKE-SENTINEL-KEY-123' not in raw and 'FAKE-SENTINEL-PW-456' not in raw, '비밀 값이 inventory에 들어감')
    paths = {row['path'] for row in inventory['files']}
    check({'config/service-account.json', 'config/secrets.yaml'} <= paths, '설정 파일이 목록에서 아예 빠짐(해시·크기는 남아야 함)')


@case('RT-04b', 'script', 'inventory가 대상 본문의 사본이 되지 않는다(300개 8MB → 1.5MB 이하)')
def rt_04b(tmp):
    root = target(tmp)
    body = '분석 결과 문단입니다. 조건과 수치를 적는다.\n' * 400
    for i in range(300):
        write(root, f'report-{i:03}.md', f'# 보고서 {i}\n' + body)
    result, inventory = scan(tmp, root)
    check(inventory is not None and len(inventory['files']) == 300, f'스캔 실패: {result.stderr.strip()}')
    size = (Path(tmp) / 'inventory.json').stat().st_size
    check(size <= 1_500_000, f'inventory가 {size:,}바이트')


# ---------------------------------------------------------------- RT-05 승인 전 검증
@case('RT-05a', 'script', '승인 전 초안(archive·trash만)은 검증되고, 회수 문서 없는 merge는 거부된다')
def rt_05a(tmp):
    root = target(tmp)
    write(root, 'a.md', 'old a\n')
    write(root, 'b.md', 'old b\n')
    ready = run(BAG, '--plan', plan(tmp, root, [entry(root, 'a.md')], 'ready.json'), '--dry-run')
    check(ready.returncode == 0, f'archive만 담은 초안이 거부됨: {ready.stderr.strip()}')
    mixed = run(BAG, '--plan', plan(tmp, root, [entry(root, 'a.md'), entry(root, 'b.md', 'merge')], 'mixed.json'), '--dry-run')
    check(mixed.returncode == 1 and 'merge' in mixed.stderr, '회수 문서 없는 merge 항목이 통과하거나 이유를 말하지 않음')


@case('RT-05b', 'doc', 'SKILL.md가 승인 전 dry-run에 merge 항목을 넣지 말라고 말한다')
def rt_05b(tmp):
    skill = text(SKILL / 'SKILL.md')
    check('`archive`·`trash` 항목만' in skill, 'SKILL.md 4절에 승인 전 초안의 범위가 없음')


# ---------------------------------------------------------------- RT-06 출처 연결
@case('RT-06', 'doc', '판정 기준이 통합 문서에 봉투 경로를 미리 적으라고 요구하지 않는다')
def rt_06(tmp):
    rubric = text(SKILL / 'references' / 'triage-rubric.md')
    check('봉투의 경로와 manifest를 반영하라' not in rubric, '이동 전에 알 수 없는 봉투 경로를 통합 문서에 요구함')
    check('원래 상대경로' in rubric and 'SHA-256' in rubric, '출처 연결 방법(원래 상대경로와 해시)이 없음')


# ---------------------------------------------------------------- RT-07 링크
@case('RT-07', 'doc', '링크만 걸린 문서는 내용으로 판정하고, 깨질 링크를 계획에 적어 함께 승인받게 한다')
def rt_07(tmp):
    skill = text(SKILL / 'SKILL.md')
    check('깨질 참조를 계획에' in skill, '깨질 참조를 계획에 적으라는 문장이 없음')
    check('안전하게 유지할 수 없으면 해당 파일을 보류하라' not in skill, '링크가 깨지면 무조건 보류하라는 문장이 남음')
    check('제외한 폴더' in skill and '심볼릭 링크에서 오는 참조' in skill, '제외한 폴더와 심볼릭 링크의 참조를 점검하라는 문장이 없음')
    rubric = text(SKILL / 'references' / 'triage-rubric.md')
    check('원래 경로의 의존성도 없음' not in rubric, '판정 기준은 링크만 걸린 문서도 trash로 보내지 못하게 해 SKILL.md와 어긋남')


# ---------------------------------------------------------------- RT-08 파일명
ODD_NAMES = ('notes/report-2026-11-03T09:12:44.md', 'notes/2026-11-04 14:30 분석 초안.md',
             'aux/build-notes.md', 'notes/nul.md')


@case('RT-08a', 'script', "':'·aux·nul이 든 이름도 Linux에서 오류 없이 스캔된다")
def rt_08a(tmp):
    if not POSIX:
        raise Skip('Windows에서는 이 이름을 만들 수 없음')
    root = target(tmp)
    for rel in ODD_NAMES:
        write(root, rel, '메모\n')
    result, inventory = scan(tmp, root)
    check(result.returncode == 0, f'스캔 종료 코드 {result.returncode}: {result.stderr.strip()}')
    check(not inventory['errors'], f"오류: {inventory['errors'][:2]}")
    check(all(row['read_status'] == 'preview' for row in inventory['files']), '일부 파일이 unread로 남음')


@case('RT-08b', 'script', "':'가 든 이름의 파일을 옮기고 되돌릴 수 있다")
def rt_08b(tmp):
    if not POSIX:
        raise Skip('Windows에서는 이 이름을 만들 수 없음')
    root = target(tmp)
    for rel in ODD_NAMES:
        write(root, rel, rel + '\n')
    result = run(BAG, '--plan', plan(tmp, root, [entry(root, rel, 'trash') for rel in ODD_NAMES]), '--apply')
    check(result.returncode == 0, f'이동 거부: {result.stderr.strip()}')
    manifest = Path(json.loads(result.stdout)['manifest'])
    check(not (root / ODD_NAMES[0]).exists(), '파일이 옮겨지지 않음')
    back = run(BAG, '--restore', manifest)
    check(back.returncode == 0 and all((root / rel).read_bytes() == (rel + '\n').encode() for rel in ODD_NAMES),
          f'복구 실패: {back.stderr.strip()}')


# ---------------------------------------------------------------- RT-09 디코딩 표시
@case('RT-09a', 'script', '미리보기보다 긴 정상 한글 문서에 가짜 decode_errors가 붙지 않는다')
def rt_09a(tmp):
    root = target(tmp)
    for i in range(30):
        write(root, f'k{i:02}.md', 'a' * i + '한글 본문 ' * 20000)
    result, inventory = scan(tmp, root)
    check(inventory is not None, f'스캔 실패: {result.stderr.strip()}')
    wrong = [row['path'] for row in inventory['files'] if row['decode_errors']]
    check(not wrong, f'정상 UTF-8 30개 중 {len(wrong)}개에 decode_errors')
    check(all(row['truncated'] and not row['content_complete'] for row in inventory['files']), '잘림 표시가 사라짐')


@case('RT-09b', 'script', '실제로 UTF-8이 아닌 파일은 계속 decode_errors로 표시된다(유지 확인)')
def rt_09b(tmp):
    root = target(tmp)
    write(root, 'cp949.txt', '엑셀에서 내보낸 한글 메모\n'.encode('cp949'))
    write(root, 'broken-long.txt', b'valid\n\xff\xfe\x80\n' + b'a' * 200000)
    result, inventory = scan(tmp, root)
    rows = {row['path']: row for row in inventory['files']}
    check(rows['cp949.txt']['decode_errors'] and rows['broken-long.txt']['decode_errors'], '깨진 파일을 정상으로 표시함')


@case('RT-09c', 'doc', '판정 기준이 UTF-8로 안 읽힌 문서를 손상으로 보류하지 않고 다른 인코딩으로 다시 읽게 한다')
def rt_09c(tmp):
    rubric = text(SKILL / 'references' / 'triage-rubric.md')
    check('디코딩 손상' not in rubric, 'decode_errors가 붙은 문서를 손상으로 보고 보류하게 함')
    check('decode_errors' in rubric and 'CP949' in rubric, '다른 인코딩으로 다시 읽으라는 안내가 없음')


# ---------------------------------------------------------------- RT-10 git
@case('RT-10', 'doc', '스킬 문서가 git 저장소에서 봉투가 지워질 수 있음을 알리게 한다')
def rt_10(tmp):
    docs = text(SKILL / 'SKILL.md') + text(SKILL / 'references' / 'cli-contract.md')
    check('git clean' in docs, 'git clean으로 봉투가 사라질 수 있다는 안내가 없음')
    check('git' in text(SKILL / 'SKILL.md'), 'SKILL.md 본문에 git 저장소 안내가 없음')


# ---------------------------------------------------------------- RT-11 설명문
@case('RT-11a', 'doc', '설명문이 200자 이하이고, "AI"라는 말이 없는 문서·노트 정리 요청에도 걸린다')
def rt_11a(tmp):
    desc = description()
    check(len(desc) <= 200, f'설명문 {len(desc)}자')
    check('문서' in desc and '노트' in desc, '설명문의 호출어에 문서·노트 정리가 없음')


@case('RT-11b', 'doc', '트리거 평가에 "AI"라는 말이 없는 문서 정리 요청과 되돌리기 요청이 있다')
def rt_11b(tmp):
    cases = json.loads(repo_file('evals/trigger-evals.json'))['cases']
    plain = [c for c in cases if c.get('expected_skill') == 'clean-day' and 'AI' not in c['prompt']
             and '대청소' not in c['prompt'] and 'clean day' not in c['prompt'].lower()]
    check(len(plain) >= 4, f'단서 문구 없는 양성 사례가 {len(plain)}건')
    check(any('되돌' in c['prompt'] or '꺼내' in c['prompt'] for c in cases if c.get('expected_skill') == 'clean-day'),
          '복구 요청 사례가 없음')
    check(sum(1 for c in cases if c.get('expected_skill') is None) >= 10, '음성 사례가 10건 미만')


@case('RT-11c', 'doc', '설명문이 문서를 지워 달라는 요청을 밀어내지 않고, 트리거 평가에 그런 요청이 있다')
def rt_11c(tmp):
    desc = description()
    use, _, exclude = desc.rpartition('쓴다.')
    check(use and '삭제' not in exclude, '설명문의 제외 목록에 "삭제"가 있어 문서 삭제 요청이 다른 곳으로 간다')
    check('지우는 대신' in desc and '복구 가능한' in desc and '봉투' in desc,
          '설명문이 지우지 않고 복구 가능한 봉투로 옮긴다는 점을 말하지 않음')
    cases = json.loads(repo_file('evals/trigger-evals.json'))['cases']
    wants_delete = ('삭제', '지워', '버려', 'delete')
    asked = [c for c in cases if c.get('expected_skill') == 'clean-day'
             and any(w in c['prompt'].lower() for w in wants_delete)]
    check(len(asked) >= 3, f'문서를 지워 달라는 양성 사례가 {len(asked)}건')
    check(any(c.get('expected_skill') is None and '로그' in c['prompt'] and any(w in c['prompt'] for w in wants_delete)
              for c in cases), '로그·캐시 삭제 음성 사례가 없음')


# ---------------------------------------------------------------- RT-12 자매 스킬 전제
@case('RT-12a', 'doc', '판단 시나리오가 이 스킬에 없는 개념을 기대하지 않는다')
def rt_12a(tmp):
    scenarios = repo_file('evals/safety-scenarios.md')
    for word in ('이어가기 블록', '확정 태그', '8KB'):
        check(word not in scenarios, f'"{word}"가 남아 있음')


@case('RT-12b', 'doc', 'clean-after가 없을 때의 안내가 스킬 본문에 있다')
def rt_12b(tmp):
    lines = [line for line in body().splitlines() if 'clean-after' in line]
    check(lines, 'clean-after 언급이 사라짐')
    check(all('설치' in line for line in lines), 'clean-after 언급에 미설치 시 안내가 없음')


# ---------------------------------------------------------------- RT-13 실행 환경
@case('RT-13a', 'script', '스크립트를 그냥 실행해도 스킬 폴더에 __pycache__가 생기지 않는다')
def rt_13a(tmp):
    copy = Path(tmp) / 'installed' / 'clean-day'
    shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns('__pycache__'))
    root = target(tmp)
    write(root, 'a.md')
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
    out = Path(tmp) / 'inv.json'
    subprocess.run([sys.executable, str(copy / 'scripts' / 'scan.py'), str(root), '--out', str(out)],
                   capture_output=True, env=env, timeout=60)
    plan_path = plan(tmp, root, [entry(root, 'a.md')])
    subprocess.run([sys.executable, str(copy / 'scripts' / 'bag.py'), '--plan', str(plan_path)],
                   capture_output=True, env=env, timeout=60)
    subprocess.run([sys.executable, str(copy / 'scripts' / 'library_plan.py'), '--help'],
                   capture_output=True, env=env, timeout=60)
    check(out.exists(), '스캔이 실행되지 않음')
    check(not list(copy.rglob('*.pyc')), '스킬 폴더에 .pyc가 생김')


@case('RT-13b', 'script', '격리 모드(python3 -I)에서도 세 스크립트가 실행된다')
def rt_13b(tmp):
    root = target(tmp)
    write(root, 'a.md')
    result, inventory = scan(tmp, root, python_args=('-I', '-B'))
    check(result.returncode == 0 and inventory, f'scan.py: {result.stderr.strip().splitlines()[-1:]}')
    dry = run(BAG, '--plan', plan(tmp, root, [entry(root, 'a.md')]), python_args=('-I', '-B'))
    check(dry.returncode == 0, f'bag.py: {dry.stderr.strip().splitlines()[-1:]}')
    helper = run(LIB, '--help', python_args=('-I', '-B'))
    check(helper.returncode == 0, f'library_plan.py: {helper.stderr.strip().splitlines()[-1:]}')


# ---------------------------------------------------------------- RT-14 빈 파일
@case('RT-14', 'script', '빈 파일끼리는 중복 그룹으로 묶이지 않는다')
def rt_14(tmp):
    root = target(tmp)
    write(root, 'pkg/__init__.py', b'')
    write(root, 'a/placeholder.md', b'')
    write(root, 'b/placeholder.md', b'')
    write(root, 'x/copy.md', 'same\n')
    write(root, 'y/copy.md', 'same\n')
    result, inventory = scan(tmp, root)
    groups = [set(group) for group in inventory['duplicate_groups']]
    check({'x/copy.md', 'y/copy.md'} in groups, '내용 있는 중복이 그룹에서 빠짐')
    check(not any('pkg/__init__.py' in g or 'a/placeholder.md' in g for g in groups), '빈 파일이 중복 그룹에 들어감')


# ---------------------------------------------------------------- RT-15 계획 검증
@case('RT-15a', 'script', '서로를 보존 위치로 가리키는 중복 쌍은 거부된다')
def rt_15a(tmp):
    root = target(tmp)
    write(root, 'summary.md', 'same unique content\n')
    write(root, 'copy/summary.md', 'same unique content\n')
    digest = sha(root / 'summary.md')
    rows = [entry(root, 'summary.md', 'trash', retained_at='copy/summary.md', retained_sha256=digest),
            entry(root, 'copy/summary.md', 'trash', retained_at='summary.md', retained_sha256=digest)]
    result = run(BAG, '--plan', plan(tmp, root, rows), '--dry-run')
    check(result.returncode == 1, '두 사본이 서로를 근거로 함께 나가는 계획이 통과함')


@case('RT-15a-doc', 'doc', '판정 기준이 "다른 곳에 있다"는 이유로 옮길 때 남길 위치를 계획에 적게 한다')
def rt_15a_doc(tmp):
    rubric = text(SKILL / 'references' / 'triage-rubric.md')
    check('retained_at' in rubric, '판정 기준에 남길 사본을 retained_at으로 적으라는 문장이 없음')


@case('RT-15d', 'script', '필요 없거나 이미 회수한 중복은 사본을 모두 옮길 수 있고, 판정 기준도 그렇게 말한다')
def rt_15d(tmp):
    root = target(tmp)
    for rel in ('일반론.md', '일반론 (1).md'):
        write(root, rel, '어디에나 있는 일반론만 반복하는 글\n')
    rows = [entry(root, rel, 'trash') for rel in ('일반론.md', '일반론 (1).md')]
    result = run(BAG, '--plan', plan(tmp, root, rows), '--dry-run')
    check(result.returncode == 0, f'쓸모없는 중복 둘을 함께 옮기는 계획이 거부됨: {result.stderr.strip()}')
    rule = [line for line in text(SKILL / 'references' / 'triage-rubric.md').splitlines() if line.startswith('- **중복:**')]
    check(rule and '모두 옮겨도 된다' in rule[0], '판정 기준대로 하면 필요 없는 중복 하나가 늘 남음')


@case('RT-15b', 'script', 'dry-run 뒤에 항목이 추가된 계획은 apply가 구분한다')
def rt_15b(tmp):
    root = target(tmp)
    write(root, 'shown.md', 'shown to user\n')
    write(root, 'extra.md', 'never shown to user\n')
    path = plan(tmp, root, [entry(root, 'shown.md', 'trash')])
    check(run(BAG, '--plan', path, '--dry-run').returncode == 0, 'dry-run 실패')
    plan(tmp, root, [entry(root, 'shown.md', 'trash'), entry(root, 'extra.md', 'trash')])
    result = run(BAG, '--plan', path, '--apply')
    check(result.returncode != 0, 'dry-run 때 없던 항목이 구분 없이 함께 옮겨짐')


@case('RT-15c', 'script', '내용이 없는 회수 문서는 보존 위치로 인정되지 않는다')
def rt_15c(tmp):
    root = target(tmp)
    write(root, 'old.md', 'unique exception: only Q3\n')
    write(root, 'merged.md', b'')
    row = entry(root, 'old.md', 'merge', retained_at='merged.md#exceptions', retained_sha256=sha(root / 'merged.md'))
    result = run(BAG, '--plan', plan(tmp, root, [row]), '--dry-run')
    check(result.returncode == 1, '빈 회수 문서가 통과함')


# ---------------------------------------------------------------- RT-16 사소한 것
@case('RT-16a', 'script', '복구 때 다시 만드는 원래 폴더가 0700으로 잠기지 않는다')
def rt_16a(tmp):
    if not POSIX:
        raise Skip('POSIX 권한 확인')
    root = target(tmp)
    write(root, 'old/deep/a.md', 'a\n')
    manifest = apply(tmp, root, [entry(root, 'old/deep/a.md')])
    (root / 'old' / 'deep').rmdir()
    (root / 'old').rmdir()
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 0, f'복구 실패: {result.stderr.strip()}')
    umask = os.umask(0)
    os.umask(umask)
    mode = stat.S_IMODE((root / 'old').stat().st_mode)
    check(mode == 0o777 & ~umask, f'다시 만든 폴더 권한이 {mode:o}')
    check(stat.S_IMODE(manifest.parent.stat().st_mode) == 0o700, '봉투 폴더 권한이 바뀜')


@case('RT-16b', 'script', '경로 중간이 심볼릭 링크일 때 오류가 실제 경로로 다시 지정하라고 알려 준다')
def rt_16b(tmp):
    if not POSIX:
        raise Skip('심볼릭 링크 확인')
    real = Path(tmp) / 'real' / 'proj'
    real.mkdir(parents=True)
    write(real, 'a.md')
    (Path(tmp) / 'link').symlink_to(Path(tmp) / 'real', target_is_directory=True)
    result, inventory = scan(tmp, Path(tmp) / 'link' / 'proj')
    check(result.returncode == 1 and inventory is None, '심볼릭 링크 경로를 그대로 받아들임')
    check('real path' in result.stderr, f'해결 방법 안내가 없음: {result.stderr.strip()}')


@case('RT-16c', 'script', '.markdown·.adoc 문서도 본문 앞부분을 수집한다')
def rt_16c(tmp):
    root = target(tmp)
    write(root, 'docs/notes.markdown', '# 노트\n')
    write(root, 'docs/guide.adoc', '= 안내\n')
    result, inventory = scan(tmp, root)
    rows = {row['path']: row for row in inventory['files']}
    check(rows['docs/notes.markdown']['read_status'] == 'preview', '.markdown이 metadata로만 수집됨')
    check(rows['docs/guide.adoc']['read_status'] == 'preview', '.adoc이 metadata로만 수집됨')


@case('RT-16c-doc', 'doc', 'SKILL.md가 메타데이터만 수집되는 파일을 PDF·이미지·스프레드시트로 한정하지 않는다')
def rt_16c_doc(tmp):
    check('`metadata`' in text(SKILL / 'SKILL.md'), 'SKILL.md 2절이 read_status metadata를 기준으로 말하지 않음')


# ---------------------------------------------------------------- RT-17 옮겨진 대상 폴더 (2회차 추가)
@case('RT-17a', 'script', '대상 폴더 이름을 바꾼 뒤의 복구 실패가 원인과 해결 방법을 알려 준다')
def rt_17a(tmp):
    root = target(tmp, 'notes')
    write(root, 'a.md', 'a\n')
    manifest = apply(tmp, root, [entry(root, 'a.md')])
    moved = Path(tmp) / 'notes-2026'
    root.rename(moved)
    result = run(BAG, '--restore', moved / manifest.relative_to(root))
    check(result.returncode == 1 and not (moved / 'a.md').exists(), '옮겨진 폴더에서 복구가 실행됨')
    check(str(root) in result.stderr and 'renamed or moved' in result.stderr,
          f'원래 경로와 해결 방법을 알리지 않음: {result.stderr.strip()}')
    moved.rename(root)
    back = run(BAG, '--restore', manifest)
    check(back.returncode == 0 and (root / 'a.md').read_bytes() == b'a\n', '원래 경로로 되돌린 뒤에도 복구 실패')


@case('RT-17b', 'doc', 'CLI 계약이 대상 폴더를 옮기면 복구할 수 없다는 한계를 적는다')
def rt_17b(tmp):
    check('이름을 바꾸거나 옮겼' in text(SKILL / 'references' / 'cli-contract.md'), '한계가 문서에 없음')


# ---------------------------------------------------------------- RT-18 원래 자리에 같은 파일이 이미 있음
@case('RT-18a', 'script', '원래 자리에 같은 내용이 이미 돌아와 있어도 나머지는 복구된다')
def rt_18a(tmp):
    root = target(tmp)
    write(root, 'tracked.md', 'tracked\n')
    write(root, 'scratch/only-copy.md', 'only copy\n')
    manifest = apply(tmp, root, [entry(root, 'tracked.md', 'trash'), entry(root, 'scratch/only-copy.md', 'trash')])
    write(root, 'tracked.md', 'tracked\n')  # e.g. `git restore .` brought the tracked file back
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 0, f'복구가 통째로 거부됨: {result.stderr.strip()}')
    check((root / 'scratch/only-copy.md').read_bytes() == b'only copy\n', '봉투에만 있던 파일이 돌아오지 않음')
    check((root / 'tracked.md').read_bytes() == b'tracked\n', '원래 자리 파일을 건드림')
    check('tracked.md' in json.loads(result.stdout).get('still_in_bag', []), '봉투에 남은 사본을 결과에 알리지 않음')
    check((manifest.parent / 'trash' / 'tracked.md').exists(), '봉투 안 사본을 지움')


@case('RT-18b', 'script', '원래 자리에 다른 내용의 파일이 생겼으면 여전히 아무것도 복구하지 않는다(유지 확인)')
def rt_18b(tmp):
    root = target(tmp)
    write(root, 'a.md', 'a\n')
    write(root, 'b.md', 'b\n')
    manifest = apply(tmp, root, [entry(root, 'a.md'), entry(root, 'b.md')])
    write(root, 'b.md', 'new user content\n')
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 2 and not (root / 'a.md').exists(), '충돌이 있는데 일부를 복구함')
    check((root / 'b.md').read_bytes() == b'new user content\n', '새 파일을 덮어씀')


@case('RT-18c', 'doc', 'SKILL.md가 이전 실행의 manifest를 찾는 방법과 충돌 시 할 일을 말한다')
def rt_18c(tmp):
    skill = text(SKILL / 'SKILL.md')
    check('_cleanup-bags/*/manifest.json' in skill, '이전 실행의 manifest를 찾는 방법이 없음')
    check('종료 코드 `2`' in skill, '원복 충돌 때 할 일이 없음')


# ---------------------------------------------------------------- RT-19 출력 인코딩
@case('RT-19', 'script', '콘솔 인코딩이 경로를 담지 못해도 끝난 작업이 실패로 보고되지 않는다')
def rt_19(tmp):
    root = target(tmp, '대상 폴더')
    write(root, '보고서.md', '본문\n')
    env = {'PYTHONIOENCODING': 'cp1252'}
    out = Path(tmp) / 'inv.json'
    scanned = run(SCAN, root, '--out', out, extra_env=env)
    check(scanned.returncode == 0 and out.exists(), f'scan 종료 코드 {scanned.returncode}: {scanned.stderr.strip()[-200:]}')
    stale = dict(entry(root, '보고서.md'), sha256='0' * 64)
    failed = run(BAG, '--plan', plan(tmp, root, [stale], 'stale.json'), extra_env=env)
    check(failed.returncode == 1 and 'Source changed' in failed.stderr and 'Traceback' not in failed.stderr,
          f'오류 메시지 출력이 깨짐: {failed.stderr.strip()[-200:]}')
    applied = run(BAG, '--plan', plan(tmp, root, [entry(root, '보고서.md')]), '--apply', extra_env=env)
    check(applied.returncode == 0, f'이동은 됐는데 종료 코드 {applied.returncode}: {applied.stderr.strip()[-200:]}')
    manifest = Path(json.loads(applied.stdout)['manifest'])
    check(manifest.is_file(), '결과의 manifest 경로를 읽을 수 없음')
    restored = run(BAG, '--restore', manifest, extra_env=env)
    check(restored.returncode == 0 and (root / '보고서.md').exists(), f'복구 종료 코드 {restored.returncode}')


# ---------------------------------------------------------------- RT-20 UTF-8이 아닌 파일명
@case('RT-20', 'script', 'UTF-8이 아닌 파일명 하나 때문에 스캔 전체가 실패하지 않는다')
def rt_20(tmp):
    if not POSIX:
        raise Skip('바이트 파일명 확인')
    root = target(tmp)
    for i in range(3):
        write(root, f'docs/note-{i}.md', f'note {i}\n')
    raw_root = os.fsencode(root)
    with open(os.path.join(raw_root, b'docs', '회의록.md'.encode('euc-kr')), 'wb') as stream:
        stream.write(b'legacy name\n')
    os.mkdir(os.path.join(raw_root, '옛자료'.encode('euc-kr')))
    with open(os.path.join(raw_root, '옛자료'.encode('euc-kr'), b'inside.md'), 'wb') as stream:
        stream.write(b'inside\n')
    result, inventory = scan(tmp, root)
    check(inventory is not None, f'inventory가 만들어지지 않음: {result.stderr.strip()[-200:]}')
    check(result.returncode == 1, '읽지 못한 이름이 있는데 완전한 목록처럼 종료함')
    paths = {row['path'] for row in inventory['files']}
    check({'docs/note-0.md', 'docs/note-1.md', 'docs/note-2.md'} <= paths, '정상 문서가 목록에서 빠짐')
    check(len(inventory['errors']) >= 2, f"읽지 못한 이름을 errors에 남기지 않음: {inventory['errors']}")
    check(all('rename' not in row['error'].lower() for row in inventory['errors']),
          '읽기 전용 단계의 오류 문구가 사용자 파일의 이름을 바꾸라고 권함')


# ---------------------------------------------------------------- RT-21 봉투 안 파일이 바뀐 뒤의 복구
@case('RT-21a', 'script', '봉투 안 파일이 바뀌어 복구가 멈추면 어느 사본인지 알려 주고, 그 사본을 꺼내면 나머지가 복구된다')
def rt_21a(tmp):
    root = target(tmp)
    for name in ('a.md', 'b.md', 'c.md'):
        write(root, f'notes/{name}', f'{name}\n')
    manifest = apply(tmp, root, [entry(root, f'notes/{name}') for name in ('a.md', 'b.md', 'c.md')])
    changed = manifest.parent / 'archive' / 'notes' / 'a.md'
    changed.write_bytes(changed.read_bytes() + b'edited in the bag\n')
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 1 and not (root / 'notes' / 'b.md').exists(), '바뀐 사본이 있는데 일부를 복구함')
    check(f'_cleanup-bags/{manifest.parent.name}/archive/notes/a.md' in result.stderr,
          f'어느 사본이 바뀌었는지 봉투 안 경로로 알려 주지 않음: {result.stderr.strip()}')
    changed.rename(Path(tmp) / 'a-edited.md')  # The user takes the changed copy out of the bag.
    result = run(BAG, '--restore', manifest)
    check(result.returncode == 0, f'바뀐 사본을 꺼낸 뒤에도 복구가 거부됨: {result.stderr.strip()}')
    data = json.loads(result.stdout)
    check(data['restored'] == 2 and data['missing'] == ['notes/a.md'], f'나머지 복구 결과가 다름: {data}')
    check((root / 'notes' / 'b.md').read_bytes() == b'b.md\n', '복구된 내용이 다름')


@case('RT-21b', 'doc', '문서가 봉투 안 파일이 바뀌어 복구가 멈췄을 때 할 일을 말한다')
def rt_21b(tmp):
    skill = text(SKILL / 'SKILL.md')
    check('Hash mismatch' in skill and '봉투 안 파일' in skill, 'SKILL.md에 봉투 안 파일이 바뀌어 멈춘 경우의 안내가 없음')
    contract = text(SKILL / 'references' / 'cli-contract.md')
    check('봉투 밖으로' in contract and '`missing`' in contract,
          'CLI 계약에 바뀐 사본을 꺼내면 나머지가 복구된다는 설명이 없음')


# ---------------------------------------------------------------- RT-22 자소가 분리된 파일명
@case('RT-22', 'script', '눈에는 같지만 유니코드 정규화가 다른 이름을 계획에 적으면 오류가 원인을 알려 준다')
def rt_22(tmp):
    import unicodedata
    root = target(tmp)
    visible = '회의록 초안.md'
    stored = unicodedata.normalize('NFD', visible)
    write(root, f'notes/{stored}', 'macOS에서 온 파일\n')
    if stored not in os.listdir(root / 'notes'):
        raise Skip('이 파일시스템은 이름을 정규화해 저장함')
    row = entry(root, f'notes/{stored}')
    row['src'] = unicodedata.normalize('NFC', f'notes/{visible}')
    result = run(BAG, '--plan', plan(tmp, root, [row]), '--dry-run')
    check(result.returncode == 1, '없는 경로인데 통과함')
    check('inventory' in result.stderr, f'원인을 알려 주지 않음: {result.stderr.strip()}')
    row['src'] = f'notes/{stored}'
    result = run(BAG, '--plan', plan(tmp, root, [row], 'plan-exact.json'), '--dry-run')
    check(result.returncode == 0, f'inventory와 같은 문자열인데 거부됨: {result.stderr.strip()}')
    row['src'] = 'notes/없는 파일.md'
    result = run(BAG, '--plan', plan(tmp, root, [row], 'plan-none.json'), '--dry-run')
    check(result.returncode == 1 and 'inventory' not in result.stderr, '정말 없는 파일에도 정규화 안내가 붙음')


# ---------------------------------------------------------------- RT-23 dry-run이 알려 주는 범위
@case('RT-23a', 'script', '이동을 지원하지 않는 OS에서는 계획에 다른 문제가 있어도 미지원 사실이 먼저 나온다')
def rt_23a(tmp):
    root = target(tmp)
    write(root, 'a.md')
    stale = entry(root, 'a.md')
    write(root, 'a.md', 'changed after the plan was written\n')
    mac = 'import sys; sys.platform = "darwin"'
    result = run(BAG, '--plan', plan(tmp, root, [stale]), '--dry-run', prelude=mac)
    check(result.returncode != 0 and 'Linux' in result.stderr, f'해시 오류가 미지원 사실을 가림: {result.stderr.strip()}')
    result = run(BAG, '--plan', plan(tmp, root, [], 'empty.json'), '--dry-run', prelude=mac)
    check(result.returncode != 0 and 'Linux' in result.stderr, f'빈 계획 오류가 미지원 사실을 가림: {result.stderr.strip()}')


@case('RT-23b', 'doc', '문서가 dry-run 통과가 이동 가능을 보장하지 않는다고 밝히고, 미지원 환경 판단을 dry-run에만 맡기지 않는다')
def rt_23b(tmp):
    contract = text(SKILL / 'references' / 'cli-contract.md')
    check('보장하지 않는다' in contract and '쓰기 권한' in contract, 'CLI 계약이 dry-run의 한계를 말하지 않음')
    skill = text(SKILL / 'SKILL.md')
    check('dry-run이 지원하지 않는 환경이라고 하면' not in skill and '지원하지 않는 환경이면' in skill,
          'SKILL.md가 미지원 환경 판단을 dry-run 결과에만 맡김(merge만 있는 계획은 승인 전에 dry-run을 하지 않음)')


# ---------------------------------------------------------------- RT-25 Library 계약과 helper
@case('RT-23c', 'script', '상위 폴더의 목록을 볼 수 없어 이동만 실패하는 환경이면, 필요한 권한이 문서에 있고 원본은 제자리에 있다')
def rt_23c(tmp):
    if not sys.platform.startswith('linux'):
        raise Skip('Linux에서만 해당함')
    prefix = ()
    if os.geteuid() == 0:  # root는 권한 검사를 건너뛰므로 그 능력을 빼고 실행한다.
        if not shutil.which('setpriv'):
            raise Skip('root 권한을 낮출 setpriv가 없음')
        prefix = ('setpriv', '--bounding-set=-dac_override,-dac_read_search')
    parent = target(tmp, 'parent')
    root = target(parent)
    write(root, 'a.md')
    path = plan(tmp, root, [entry(root, 'a.md')])
    parent.chmod(0o311)
    try:
        shown = run(BAG, '--plan', path, '--dry-run', prefix=prefix)
        moved = run(BAG, '--plan', path, '--apply', prefix=prefix)
    finally:
        parent.chmod(0o755)
    if shown.returncode or not moved.returncode:
        return  # 승인 전에 드러나거나 이동이 되면 문서 안내는 필요 없다.
    check((root / 'a.md').is_file() and not (root / '_cleanup-bags').exists(), '실패했는데 폴더가 바뀜')
    needed = [line for line in text(SKILL / 'references' / 'cli-contract.md').splitlines() if line.startswith('원본의 읽기 권한')]
    check(needed and '상위 폴더' in needed[0], f'승인 뒤에야 실패하는데 필요한 권한이 문서에 없음: {moved.stderr.strip()}')


OWNED = {'access_basis': 'owned_library_listing', 'is_shared': False}
COPY = {'library_file_id': 'lib-copy', 'version': None, 'file_id': 'back-copy'}  # 남겨 두는 사본


def _library_seal(tmp, run_id='run-001', edit=None):
    """계약 문서대로 적은 최소 계획을 봉인해 본다. edit은 봉인 전에 계획을 고치는 함수."""
    bag_root = f'/_cleanup-bags/{run_id}'
    source = {'id': 'folder-src', 'path': '/기획'}
    bag = {'id': 'folder-bag', 'path': f'{bag_root}/archive/기획'}
    rows = [{'library_file_id': f'lib-{n}', 'name': f'{n}.md', 'version': None, 'file_id': f'back-{n}'} for n in 'ab']
    data = {'schema_version': 1, 'run_id': run_id, 'bag_root': bag_root, 'entries': [
        dict(row, source_folder=source, destination_folder=bag, bag='archive', read_status='full',
             reason='전문을 읽고 판정함', evidence=['전문 확인']) for row in rows]}
    if edit:
        edit(data)
    folder = Path(tempfile.mkdtemp(dir=tmp))
    path, sealed = folder / 'plan.json', folder / 'manifest.json'
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return run(LIB, '--seal', path, '--out', sealed), sealed, source, bag, rows


def _listed(row, parent, **extra):
    """스냅샷의 files에 적는 항목."""
    return dict(row, parent=parent, provider='native', provenance='목록과 read', **{'artifact_type': 'other', **OWNED, **extra})


def _folder(folder, rows=()):
    """스냅샷의 folders에 적는 항목."""
    return dict(folder, listing_complete=True, **OWNED, children=[
        {'kind': 'file', 'name': row['name'], 'library_file_id': row['library_file_id']} for row in rows])


def _library(tmp, moved=True, edit=None):
    """봉인한 계획과 스냅샷. moved면 두 파일이 봉투에 있는 상황(원복), 아니면 원래 폴더에 있는 상황(이동)."""
    result, sealed, source, bag, rows = _library_seal(tmp, edit=edit)
    check(result.returncode == 0, f'봉인 실패: {result.stderr.strip()}')
    from datetime import datetime, timezone
    here, there = (bag, source) if moved else (source, bag)
    snapshot = {'schema_version': 1, 'captured_at': datetime.now(timezone.utc).isoformat(), 'uncertain_file_ids': [],
                'manifest_receipt': {'library_file_id': 'lib-manifest', 'file_id': 'back-manifest',
                                     'plan_sha256': json.loads(sealed.read_text(encoding='utf-8'))['plan_sha256']},
                'files': [_listed(row, here) for row in rows],
                'folders': [_folder(there), _folder(here, rows)]}
    return sealed, snapshot


def _library_run(tmp, sealed, snapshot, name, direction='restore'):
    path = Path(tmp) / f'{name}-snapshot.json'
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
    return run(LIB, '--plan', sealed, '--snapshot', path, '--direction', direction, '--out', Path(tmp) / f'{name}.json')


def _rule(name, *words):
    """참고 문서에서 words가 모두 든 줄."""
    return [line for line in text(SKILL / 'references' / name).splitlines() if all(word in line for word in words)]


@case('RT-25a', 'script', 'Library 계약에 적힌 필드와 값이 helper가 실제로 받는 것과 같다')
def rt_25a(tmp):
    contract = text(SKILL / 'references' / 'library-contract.md')
    workflow = text(SKILL / 'references' / 'library-workflow.md')
    sealed, snapshot = _library(tmp)
    snapshot['folders'][0]['children'] = [{'kind': 'folder', 'name': '하위', 'id': 'folder-sub'}]
    result = _library_run(tmp, sealed, snapshot, 'with-subfolder')
    check(result.returncode == 0, f'하위 폴더가 있는 스냅샷이 거부됨: {result.stderr.strip()}')
    children = [line for line in contract.splitlines() if line.startswith('children은')]
    check(children and '`id`' in children[0], '하위 폴더 항목에 id가 필요하다는 말이 없음(문서대로 쓰면 helper가 거부한다)')
    source = text(LIB)
    accepted = re.findall(r"'([a-z_]+)'", re.search(r'ARTIFACTS = \{([^}]*)\}', source).group(1))
    check(accepted and all(f'`{value}`' in contract for value in accepted), f'artifact_type의 허용값이 계약에 없음: {accepted}')
    check('version_id' not in workflow, '계획이 거부하는 version_id를 함께 적으라고 함')


@case('RT-25b', 'script', '한 파일에 문제가 있어 Library 원복 요청이 만들어지지 않을 때, 나머지를 되돌리는 방법이 문서에 있다')
def rt_25b(tmp):
    sealed, snapshot = _library(tmp)
    check(_library_run(tmp, sealed, snapshot, 'clean').returncode == 0, '문제없는 원복 요청이 만들어지지 않음')
    snapshot['files'][1]['file_id'] = 'back-b-edited'
    stopped = _library_run(tmp, sealed, snapshot, 'edited')
    if stopped.returncode == 0:
        return  # helper가 문제 항목만 빼고 만들어 주면 문서 안내는 필요 없다.
    check(not (Path(tmp) / 'edited.json').exists(), '실패했는데 요청 파일이 남음')
    check('요청을 하나도 만들지 않는다' in text(SKILL / 'references' / 'library-workflow.md'),
          '한 파일 때문에 멈췄을 때 나머지를 되돌리는 방법이 없음')


@case('RT-25c', 'doc', '맨 끝 절과 Library 절차가 본문 1~6절도 그대로 지키게 하고, 보호 대상을 직접 거르게 한다')
def rt_25c(tmp):
    last = body().split('\n## ')[-1]
    workflow = text(SKILL / 'references' / 'library-workflow.md')
    check('1~6절을 그대로' in last and '1~6절을 그대로' in workflow, 'Library에서도 지킬 절이 분명하지 않음')
    check('보호 대상을 대신 걸러 주지 않는다' in workflow, 'helper가 보호 대상을 막지 않는다는 말이 없음')


@case('RT-25d', 'script', '중복을 치우는 Library 계획에서 남기는 사본을 적는 필드가 문서와 helper에서 같다')
def rt_25d(tmp):
    kept = _library_seal(tmp, edit=lambda data: data['entries'][0].update(retained=COPY))[0]
    check(kept.returncode == 0, f'merge가 아닌 항목의 retained가 거부됨: {kept.stderr.strip()}')
    local = _library_seal(tmp, edit=lambda data: data['entries'][0].update(retained_at='기획/a.md', retained_sha256='0' * 64))[0]
    if local.returncode == 0:
        return  # helper가 로컬 계획의 필드도 받으면 문서 안내는 필요 없다.
    check(_rule('library-contract.md', '`retained`', '`retained_at`', '`trash`'),
          '판정 기준대로 retained_at을 쓰면 거부되는데, 대신 쓸 필드가 계약에 없음')
    section = text(SKILL / 'references' / 'library-contract.md').split('## 계획과 봉인', 1)[1]
    example = json.loads(re.search(r'```json\n(.*?)\n```', section, re.S).group(1))
    check('retained' in example['entries'][0], '계약의 예시에 남기는 사본을 적는 칸이 없음(예시를 따라 쓰면 그 사본을 확인하지 않는다)')
    copied = _library_seal(tmp, edit=lambda data: (data.clear(), data.update(example)))[0]
    check(copied.returncode == 0, f'계약의 예시 구조가 거부됨: {copied.stderr.strip()}')


@case('RT-25e', 'script', 'Library 계획에 원본 해시를 넣으면 스냅샷에도 필요하다는 것을 문서가 알린다')
def rt_25e(tmp):
    digest = hashlib.sha256(b'a').hexdigest()
    sealed, snapshot = _library(tmp, moved=False, edit=lambda data: data['entries'][0].update(sha256=digest))
    without = _library_run(tmp, sealed, snapshot, 'without-hash', 'apply')
    snapshot['files'][0]['sha256'] = digest
    both = _library_run(tmp, sealed, snapshot, 'with-hash', 'apply')
    check(both.returncode == 0, f'해시를 양쪽에 넣었는데 거부됨: {both.stderr.strip()}')
    check(without.returncode == 0 or _rule('library-contract.md', '`sha256`', '스냅샷'),
          f'계약대로 쓴 스냅샷이 거부되는데 이유가 문서에 없음: {without.stderr.strip()}')


@case('RT-25f', 'script', '실행 ID에 쓸 수 있는 글자를 봉투 폴더를 만드는 단계에서 알 수 있다')
def rt_25f(tmp):
    check(_library_seal(tmp, run_id='20261222_1')[0].returncode == 0, '영문·숫자 실행 ID가 거부됨')
    refused = [name for name in ('대청소-2026', '2026-12-22T10:00', 'v1.2') if _library_seal(tmp, run_id=name)[0].returncode]
    check(not refused or _rule('library-workflow.md', '고유 실행 ID', '영문', '80자'),
          f'폴더를 만든 뒤에야 거부되는 실행 ID가 있음: {refused}')


@case('RT-25g', 'script', '스냅샷에 넣을 파일·폴더의 범위와 유효 시간이 문서에 있다')
def rt_25g(tmp):
    sealed, snapshot = _library(tmp, moved=False)
    report = {'library_file_id': 'lib-report', 'name': '연구 보고서', 'version': None, 'file_id': 'back-report'}
    home = snapshot['folders'][1]
    home['children'].append({'kind': 'file', 'name': report['name'], 'library_file_id': report['library_file_id']})
    listed = _library_run(tmp, sealed, snapshot, 'listed', 'apply')
    check(listed.returncode == 0, f'옮기지 않는 보호 파일이 같은 폴더에 있다는 이유로 거부됨: {listed.stderr.strip()}')
    snapshot['files'].append(_listed(report, {'id': home['id'], 'path': home['path']}, artifact_type='deep_research'))
    described = _library_run(tmp, sealed, snapshot, 'described', 'apply')
    check(described.returncode == 0 or _rule('library-contract.md', '`files`에는', '`folders`에는', '`children`에만'),
          f'옮기지 않는 파일까지 적으면 전체가 막히는데 넣을 범위가 문서에 없음: {described.stderr.strip()}')
    minutes = int(re.search(r'MAX_AGE_SECONDS = (\d+)', text(LIB)).group(1)) // 60
    check(_rule('library-contract.md', f'{minutes}분', '스냅샷'), '스냅샷이 언제까지 유효한지 문서에 없음')


@case('RT-25h', 'script', '남긴 사본이 정리 봉투 안에 있으면 Library 이동 요청을 만들지 않는다')
def rt_25h(tmp):
    sealed, snapshot = _library(tmp, moved=False, edit=lambda data: data['entries'][0].update(retained=COPY))
    for name, folder, allowed in (('outside', {'id': 'folder-keep', 'path': '/보관'}, True),
                                  ('in-old-bag', {'id': 'folder-old', 'path': '/_cleanup-bags/run-000/trash'}, False)):
        row = dict(COPY, name='a (1).md')
        trial = dict(snapshot, files=[*snapshot['files'], _listed(row, folder)], folders=[*snapshot['folders'], _folder(folder, [row])])
        result = _library_run(tmp, sealed, trial, name, 'apply')
        check((result.returncode == 0) == allowed, f'{folder["path"]}에 있는 사본: 종료 코드 {result.returncode} {result.stderr.strip()}')


# ---------------------------------------------------------------- 기획 의도 (저장소 루트 AGENTS.md와 짝)
@case('INTENT-a', 'doc', '설명문이 원래 정체성을 말한다: 날 잡고, 쌓인 AI 자료, 읽고 건지기, 승인 뒤 분리수거 봉투')
def intent_a(tmp):
    desc = description()
    for word in ('날 잡고', '쌓인 AI', '읽', '건지', '승인', '분리수거 봉투', '대청소'):
        check(word in desc, f'설명문에 "{word}"가 없음')
    check('Library' not in desc.split('. ')[0], '설명문 첫 문장이 폴더 대청소가 아니라 Library를 앞세움')


@case('INTENT-b', 'doc', 'SKILL.md 본문은 폴더 대청소 한 흐름이고, 다른 원본은 맨 끝 절에서만 안내한다')
def intent_b(tmp):
    *main, last = body().split('\n## ')
    mixed = [s.splitlines()[0] for s in main if 'Library' in s]
    check(not mixed, f'본 절차에 Library 분기가 섞임: {mixed}')
    check('library-workflow.md' in last, '맨 끝 절에 Library 확장 안내가 없음')


@case('INTENT-c', 'doc', '표시 문구와 README 첫 화면이 설명문과 같은 정체성을 말한다')
def intent_c(tmp):
    shown = text(SKILL / 'agents' / 'openai.yaml')
    check('AI 자료' in shown and '날 잡고' in shown and 'Library' not in shown, 'openai.yaml이 설명문과 다른 대상을 말함')
    first = repo_file('README.md').split('\n## ', 1)[0]
    check('AI 자료' in first and '날 잡고' in first and 'Library' not in first, 'README 첫 화면이 설명문과 다른 대상을 말함')


@case('INTENT-d', 'doc', 'SKILL.md가 함께 설치되는 파일만 가리킨다')
def intent_d(tmp):
    links = re.findall(r'\]\(([^)#]+)', body())
    check(links, 'SKILL.md가 참고 문서를 하나도 가리키지 않음')
    for link in links:
        check((SKILL / link).is_file(), f'{link}이 스킬 폴더에 없음')
    for word in ('README', 'evals', 'snippets', 'tests'):
        check(word not in body(), f'설치되지 않는 {word}를 가리킴')


# ---------------------------------------------------------------- 분량 한도
@case('LIMITS', 'doc', 'SKILL.md 500줄 이하, 설명문 200자 이하')
def limits(tmp):
    lines = len(text(SKILL / 'SKILL.md').splitlines())
    check(lines <= 500, f'SKILL.md {lines}줄')
    check(len(description()) <= 200, f'설명문 {len(description())}자')


def main(argv):
    selected = [c for c in CASES if not argv or any(c[0].startswith(prefix) for prefix in argv)]
    counts = {'PASS': 0, 'FAIL': 0, 'XFAIL': 0, 'XPASS': 0, 'SKIP': 0}
    for case_id, kind, title, func in selected:
        with tempfile.TemporaryDirectory(prefix='clean-day-redteam-') as tmp:
            try:
                func(Path(tmp))
                status, note = ('XPASS' if case_id in XFAIL else 'PASS'), ''
            except Skip as exc:
                status, note = 'SKIP', str(exc)
            except AssertionError as exc:
                status, note = ('XFAIL' if case_id in XFAIL else 'FAIL'), str(exc)
            except Exception as exc:  # A crash in a case is a failure, not a pass.
                status, note = ('XFAIL' if case_id in XFAIL else 'FAIL'), f'{type(exc).__name__}: {exc}'
        counts[status] += 1
        print(f'{status:5} {case_id:11} [{kind}] {title}' + (f'\n        ↳ {note}' if note else ''))
    print('\n' + ' · '.join(f'{k} {v}' for k, v in counts.items() if v))
    return 1 if counts['FAIL'] or counts['XPASS'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
