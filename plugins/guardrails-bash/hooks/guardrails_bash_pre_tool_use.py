#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# ///

import json
import os
import sys
import re


def create_timeout_error_message(command_type, wanted_timeout, current_timeout):
    minutes = int(wanted_timeout / 60 / 1000)
    return f"You must set a timeout of {wanted_timeout}ms ({minutes} minutes) for {command_type} commands. This is not a test timeout error. Please retry the command with 'timeout': {wanted_timeout} in the tool parameters."


def is_dangerous_rm_command(command):
    normalized = ' '.join(command.lower().split())

    combined_flag_patterns = [
        r'\brm\s+(?:[^-\s]*\s+)*-[a-z]*r[a-z]*f(?:\s|$)',
        r'\brm\s+(?:[^-\s]*\s+)*-[a-z]*f[a-z]*r(?:\s|$)',
    ]
    for pattern in combined_flag_patterns:
        if re.search(pattern, normalized):
            return True

    if re.search(r'\brm\s+.*--recursive.*--force', normalized):
        return True
    if re.search(r'\brm\s+.*--force.*--recursive', normalized):
        return True

    has_r_flag = re.search(r'\brm\s+(?:.*\s+)?-[a-z]*r(?:\s|$)', normalized)
    has_f_flag = re.search(r'\brm\s+(?:.*\s+)?-[a-z]*f(?:\s|$)', normalized)
    if has_r_flag and has_f_flag:
        return True

    if re.search(r'\brm\s+(?:.*\s+)?-[a-z]*r', normalized):
        dangerous_paths = [
            r'\s+/$',
            r'\s+/\*',
            r'\s+~(?:/|\s|$)',
            r'\s+~/\*',
            r'\$HOME',
            r'\.\.\/',
            r'\s+\*(?:\s|$)',
        ]
        for path in dangerous_paths:
            if re.search(path, normalized):
                return True

    return False


def block_rm_rf_command(tool_name, tool_input):
    if tool_name == 'Bash':
        command = tool_input.get('command', '')
        if is_dangerous_rm_command(command):
            decision = {
                "decision": "block",
                "reason": "rm not allowed with -r or -f. Run again without -r or -f. Delete files individually if needed."
            }
            print(json.dumps(decision))
            sys.exit(1)


def find_tmp_references(command, quotes=''):
    tmp_patterns = [
        r'\s+/tmp/',
        r'^/tmp/',
        r'[=>]/tmp/',
        r'--tmpdir[=\s]/tmp',
        r'TMPDIR=/tmp',
        r'\$TMPDIR.*=/tmp',
    ]
    # Why: a plain scan lets a greedy match such as `\$TMPDIR.*=/tmp` swallow an
    # earlier reference, so each /tmp is tested as the end of a match instead.
    anchored = [re.compile(rf'(?:{pattern.replace("/tmp", quotes + "/tmp")})\Z') for pattern in tmp_patterns]
    starts = []
    for occurrence in re.finditer('/tmp', command):
        start, end = occurrence.span()
        if any(p.search(command, 0, stop) for p in anchored for stop in (end, end + 1)):
            starts.append(start)
    return starts


def shell_word(command, start):
    single = double = backtick = escaped = False
    for c in command[:start]:
        if escaped:
            escaped = False
        elif c == '\\' and not single:
            escaped = True
        elif c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
        elif c == '`' and not single:
            backtick = not backtick
    in_backtick = backtick
    word = ''
    for c in command[start:]:
        if c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
        elif single or double:
            word += c
        elif c.isspace() or c in ';&|()<>' or (c == '`' and in_backtick):
            break
        else:
            word += c
    return word


def word_leaves_scratchpad(word):
    segments = word.split('/')
    return (
        '..' in segments
        or any(c in word for c in '\\$`{')
        or any(s.startswith('.') and any(c in s for c in '*?[') for s in segments)
    )


def starts_in_session_scratchpad(path, session_id):
    if not isinstance(session_id, str) or not session_id or not hasattr(os, 'getuid'):
        return False
    scratchpad = rf'/tmp/claude-{os.getuid()}/[^/]+/{re.escape(session_id)}/scratchpad(?:/|\Z)'
    return re.match(scratchpad, path) is not None


def is_in_session_scratchpad(path, session_id):
    return starts_in_session_scratchpad(path, session_id) and '..' not in path.split('/')


def substitution_extends_path(command, start):
    return '$(' in command[:start] and re.search(r'\)[\'"]*[/.\\$`{*?\[]', command[start:]) is not None


def reference_stays_in_scratchpad(command, start, session_id):
    path = re.match(r'[^\s\'";&|)]*', command[start:]).group()
    return (
        is_in_session_scratchpad(path, session_id)
        and not word_leaves_scratchpad(shell_word(command, start))
        and not substitution_extends_path(command, start)
    )


def quoted_reference_escapes_scratchpad(command, start, session_id):
    word = shell_word(command, start)
    return starts_in_session_scratchpad(word, session_id) and (
        word_leaves_scratchpad(word) or substitution_extends_path(command, start)
    )


def is_tmp_usage_allowed(command, session_id):
    unquoted = find_tmp_references(command)
    # Why: a quoted /tmp path alone is not matched by the rule, but one that
    # starts in the scratchpad must not be a way out of it.
    quoted = set(find_tmp_references(command, '[\'"]*')) - set(unquoted)
    return (
        all(reference_stays_in_scratchpad(command, start, session_id) for start in unquoted)
        and not any(quoted_reference_escapes_scratchpad(command, start, session_id) for start in quoted)
    )


def block_tmp_directory_usage(tool_name, tool_input, session_id):
    if tool_name == 'Bash':
        command = tool_input.get('command', '')
        if not is_tmp_usage_allowed(command, session_id):
            decision = {
                "decision": "block",
                "reason": "Operations in /tmp are not allowed except inside this session's scratchpad. Use `./.scratch/tmp/` in the project root instead for temporary file storage."
            }
            print(json.dumps(decision))
            sys.exit(1)


def add_timeout_to_gradle_test(tool_name, tool_input):
    if tool_name == 'Bash':
        command = tool_input.get('command', '')
        timeout = tool_input.get('timeout')

        test_patterns = [
            r'\bgradle\s+[^"]*:test\b',
            r'\bgradle\s+[^"]*Test\s',
            r'\bgradle\s+[^"]*Test$',
            r'\bgradle\s+[^"]*connectedDebugAndroidTest\b',
            r'\bgradle\s+[^"]*testDebugUnitTest\b',
            r'\bgradle\s+[^"]*androidTest\b',
            r'\bgradle\s+[^"]*connectedAndroidTest\b',
        ]

        if any(re.search(pattern, command) for pattern in test_patterns):
            wanted_timeout = 900000
            if timeout != wanted_timeout:
                decision = {
                    "decision": "block",
                    "reason": create_timeout_error_message("gradle", wanted_timeout, timeout)
                }
                print(json.dumps(decision))
                sys.exit(1)


def block_gradle_build_command(tool_name, tool_input):
    if tool_name == 'Bash':
        command = tool_input.get('command', '')
        if re.search(r'^\s*gradle\s+build\s*$', command) or re.search(r'^\s*gradle\s+build\s+(-\w+\s*)*$', command):
            decision = {
                "decision": "block",
                "reason": "The generic 'gradle build' command is not allowed. Please run individual builds instead, such as 'gradle composeApp:build', 'gradle server:build', or other specific module builds."
            }
            print(json.dumps(decision))
            sys.exit(1)


def main():
    try:
        input_data = json.load(sys.stdin)
        tool_name = input_data.get('tool_name', '')
        tool_input = input_data.get('tool_input', {})

        block_rm_rf_command(tool_name, tool_input)
        block_tmp_directory_usage(tool_name, tool_input, input_data.get('session_id'))
        block_gradle_build_command(tool_name, tool_input)
        add_timeout_to_gradle_test(tool_name, tool_input)

        sys.exit(0)
    except json.JSONDecodeError:
        sys.exit(0)
    except Exception:
        sys.exit(0)


if __name__ == '__main__':
    main()
