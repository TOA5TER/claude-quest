"""The /tmp rule: blocked everywhere except this session's harness scratchpad."""

import importlib.util
import io
import json
import os
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "guardrails_bash_hook",
    Path(__file__).resolve().parent.parent
    / "hooks"
    / "guardrails_bash_pre_tool_use.py",
)
hook = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hook)

SID = "80926c2a-e176-446c-b21b-ae5583df33d1"
UID = os.getuid()
PAD = f"/tmp/claude-{UID}/-home-user-proj/{SID}/scratchpad"
REASON = (
    "Operations in /tmp are not allowed except inside this session's scratchpad. "
    "Use `./.scratch/tmp/` in the project root instead for temporary file storage."
)


def run_check(command, capsys, session_id=SID):
    """Run the /tmp check. Returns the block decision dict, or None if allowed."""
    try:
        hook.block_tmp_directory_usage("Bash", {"command": command}, session_id)
    except SystemExit as exc:
        assert exc.code == 1
        return json.loads(capsys.readouterr().out)
    return None


def assert_blocked(command, capsys, session_id=SID):
    assert run_check(command, capsys, session_id) == {
        "decision": "block",
        "reason": REASON,
    }


@pytest.mark.parametrize(
    "command",
    [
        "ls ./.scratch/tmp",
        "ls ./.scratch/tmp/out.txt",
        "git status",
    ],
)
def test_no_tmp_reference_allowed(command, capsys):
    # Why: the rule must not block the project-local scratch folder it tells users to use.
    assert run_check(command, capsys) is None


@pytest.mark.parametrize("session_id", [None, ""])
@pytest.mark.parametrize("command", [f"cat {PAD}/out.txt", "ls /tmp/foo"])
def test_missing_session_id_blocks_any_reference(command, session_id, capsys):
    # Why: with no session id no scratchpad can be proven ours, so the rule fails closed.
    assert_blocked(command, capsys, session_id)


def test_missing_session_id_without_tmp_allowed(capsys):
    # Why: a missing session id must not block commands that never touch /tmp.
    assert run_check("ls ./.scratch/tmp", capsys, None) is None


@pytest.mark.parametrize(
    "command",
    [
        f"ls {PAD}",
        f"ls {PAD}/",
        f"cat {PAD}/out.txt",
        f"{PAD}/run.sh",
        f"echo hi > {PAD}/out.txt",
        f"echo hi >{PAD}/out.txt",
        f"TMPDIR={PAD} pytest",
        f"TMPDIR={PAD}/t pytest",
        f"export TMPDIR={PAD}",
        f"mktemp --tmpdir={PAD}",
        f"mktemp --tmpdir {PAD}",
        f"cp {PAD}/a {PAD}/b",
        f"ls {PAD}/a..b",
    ],
)
def test_scratchpad_allowed(command, capsys):
    # Why: the harness tells agents to work in the scratchpad, so every common way of naming it must pass.
    assert run_check(command, capsys) is None


@pytest.mark.parametrize(
    "delimited",
    [
        f"ls {PAD};echo done",
        f"TMPDIR='x' ls {PAD}' ",
        f"bash -c 'ls {PAD}'",
        f'bash -c "ls {PAD}"',
        f"(cd . && ls {PAD})",
        f"ls {PAD}|wc -l",
        f"ls {PAD}&&echo done",
        f"ls {PAD}&",
        f"ls {PAD}\necho done",
    ],
)
def test_scratchpad_path_ends_at_delimiter(delimited, capsys):
    # Why: shell punctuation after the path must not be read as part of it and cause a false block.
    assert run_check(delimited, capsys) is None


@pytest.mark.parametrize("delimiter", [";", "'", '"', ")", "|", "&"])
def test_second_reference_after_delimiter_blocked(delimiter, capsys):
    # Why: an allowed first path must not hide a forbidden one that follows it.
    assert_blocked(f"ls {PAD}{delimiter} cat /tmp/x", capsys)
    assert_blocked(f"ls {PAD}{delimiter}X=/tmp/x", capsys)


@pytest.mark.parametrize(
    "command",
    [
        "ls /tmp/",
        "ls /tmp/foo",
        "touch /tmp/x",
        "/tmp/x.sh",
        "echo hi >/tmp/x",
        "mktemp --tmpdir /tmp",
        "mktemp --tmpdir=/tmp",
        "TMPDIR=/tmp pytest",
        "$TMPDIR_X=/tmp",
        f"ls /tmp/claude-{UID}/-home-user-proj/00000000-0000-0000-0000-000000000000/scratchpad/f",
        f"ls /tmp/claude-{UID + 1}/-home-user-proj/{SID}/scratchpad/f",
        f"ls /tmp/claude-{UID}/{SID}/scratchpad/f",
        f"ls /tmp/claude-{UID}/a/b/{SID}/scratchpad/f",
        f"ls /tmp/claude-{UID}/-home-user-proj/{SID}",
        f"ls {PAD}-evil",
        f"ls {PAD}-evil/f",
        f"ls {PAD}/..",
        f"ls {PAD}/../../..",
        f"ls {PAD}/a/../../b",
        f"ls /tmp/claude-{UID}/../{SID}/scratchpad/f",
    ],
)
def test_other_tmp_use_blocked(command, capsys):
    # Why: other sessions' folders and the rest of /tmp are what the rule protects.
    assert_blocked(command, capsys)


@pytest.mark.parametrize(
    "command",
    [
        f"cat {PAD}/out.txt /tmp/x",
        f"cat /tmp/x {PAD}/out.txt",
        f"TMPDIR={PAD} ls /tmp/x",
        f"$TMPDIR; A=/tmp; B={PAD}",
    ],
)
def test_mixed_references_blocked(command, capsys):
    # Why: one allowed reference must not excuse another forbidden one in the same command.
    assert_blocked(command, capsys)


@pytest.mark.parametrize(
    "command",
    [
        f'cat "{PAD}"/../../../../x',
        f"ls $(echo {PAD})/../../x",
        f"ls $(echo {PAD} )/../../x",
        f'ls "$(echo {PAD})"/../../x',
        f'ls $(echo "{PAD}")/../../x',
        f"ls $(echo $(echo {PAD}))/../../x",
        f'cat "{PAD}/../x"',
        f"cat {PAD}'/../../../../x'",
        f"cat {PAD}/\\.\\./\\.\\./x",
        f"ls {PAD}/$(echo ..)/x",
        f"ls {PAD}/..>out",
        f"cat {PAD}/{{..,a}}/{{..,a}}/x",
        f'cat "{PAD}/a b/../../../../../x"',
        f'{PAD}/"a b"/../../..',
        f"ls {PAD}/$UP/x",
        f"ls {PAD}/.*/x",
        f"ls {PAD}/`echo ..`/x",
        f'echo \\" ; cat "{PAD}/a b/../../x"',
    ],
)
def test_shell_expansion_out_of_scratchpad_blocked(command, capsys):
    # Why: the shell joins and expands words, so a safe-looking prefix can still leave the scratchpad.
    assert_blocked(command, capsys)


@pytest.mark.parametrize(
    "command",
    [
        f'cat "{PAD}/out.txt"',
        f"cat '{PAD}/out.txt'",
        f'cat "{PAD}/a b/c.txt"',
        f"cat {PAD}/'a b'/c.txt",
        f"ls {PAD}/*.log",
        f"ls {PAD}/.hidden",
        f"echo $(cat {PAD}/a)",
        f'echo "$(cat {PAD}/a)"',
        f"echo $(date); cat {PAD}/a",
        f"echo `cat {PAD}/a`",
        f"echo hi >{PAD}/out",
        f'x="{PAD}" && cd ..',
        f"cat > {PAD}/out <<'EOF'\nit's here\nEOF",
    ],
)
def test_scratchpad_shell_words_allowed(command, capsys):
    # Why: the escape guard must not reject ordinary quoting, substitution or globs inside the scratchpad.
    assert run_check(command, capsys) is None


@pytest.mark.parametrize("session_id", [".*", "[0-9a-f-]+", "(", "a|b", 5, ["x"]])
def test_session_id_metacharacters_compared_literally(session_id, capsys):
    # Why: a session id read as a regex or a non-string would widen or crash the allowance.
    assert_blocked(f"ls {PAD}/f", capsys, session_id)


def test_session_id_with_metacharacters_matches_itself(capsys):
    # Why: literal comparison must still accept the exact id.
    command = f"ls /tmp/claude-{UID}/-proj/a.+b/scratchpad/f"
    assert run_check(command, capsys, "a.+b") is None
    assert_blocked(f"ls /tmp/claude-{UID}/-proj/aXXb/scratchpad/f", capsys, "a.+b")


def test_platform_without_getuid_blocks(capsys, monkeypatch):
    # Why: a crash in the hook exits 0, so a missing getuid would otherwise allow everything.
    monkeypatch.delattr(hook.os, "getuid")
    assert_blocked(f"ls {PAD}", capsys)


def test_non_bash_tool_ignored():
    # Why: only Bash commands run in a shell, so other tools must not be judged by this rule.
    hook.block_tmp_directory_usage("Read", {"command": "ls /tmp/x"}, SID)


@pytest.mark.parametrize("extra, exit_code", [({"session_id": SID}, 0), ({}, 1)])
def test_main_passes_session_id(extra, exit_code, monkeypatch):
    # Why: the allowance is dead if the entry point drops the session id from the hook input.
    payload = {"tool_name": "Bash", "tool_input": {"command": f"ls {PAD}"}, **extra}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    with pytest.raises(SystemExit) as exc:
        hook.main()
    assert exc.value.code == exit_code
