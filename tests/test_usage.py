import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from baton import usage  # noqa: E402

# Absolute on every system: summarize() resolves the project (on Windows /work/p becomes D:\work\p).
P, Q = str(Path('/work/p').resolve()), str(Path('/work/q').resolve())


def stamp(minutes_ago):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat().replace('+00:00', 'Z')


def claude_call(minutes_ago, message_id, fresh, read, write=0, output=10, model='claude-opus-5-5', **extra):
    return {'type': 'assistant', 'timestamp': stamp(minutes_ago), 'sessionId': 'c1', 'cwd': P,
            'entrypoint': 'claude-vscode', 'isSidechain': False,
            'message': {'id': message_id, 'model': model, 'role': 'assistant', 'content': [{'type': 'text', 'text': 'x'}],
                        'usage': {'input_tokens': fresh, 'cache_read_input_tokens': read,
                                  'cache_creation_input_tokens': write, 'output_tokens': output}}, **extra}


def codex_tokens(minutes_ago, last_input, total, window=475000):
    return {'timestamp': stamp(minutes_ago), 'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {
        'total_token_usage': {'input_tokens': total, 'cached_input_tokens': 0, 'output_tokens': 5, 'total_tokens': total + 5},
        'last_token_usage': {'input_tokens': last_input, 'cached_input_tokens': 0, 'output_tokens': 5},
        'model_context_window': window}}}


def codex_meta(session, source='vscode', cwd=P):
    return [{'timestamp': stamp(60), 'type': 'session_meta', 'payload': {'id': session, 'cwd': cwd, 'source': source,
                                                                          'originator': 'codex_vscode'}},
            {'timestamp': stamp(60), 'type': 'turn_context', 'payload': {'cwd': cwd, 'model': 'gpt-6.1-sol'}}]


class ContextTest(unittest.TestCase):
    """The context size of each conversation (input of its last request), read from the agents' own logs."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.claude = self.tmp / 'claude'
        self.codex = self.tmp / 'codex'
        patches = [mock.patch.object(usage, 'SOURCES', {'claude': (self.claude, '*.jsonl'),
                                                         'codex': (self.codex, 'rollout-*.jsonl')}),
                   mock.patch.object(usage, 'CACHE', self.tmp / 'cache.json'),
                   mock.patch.object(usage, 'CLAUDE_CONFIG', self.tmp / 'none.json'),
                   mock.patch.object(usage, 'CLAUDE_USER_SETTINGS', self.tmp / 'settings.json'),
                   mock.patch.object(usage, 'CLAUDE_CATALOG', self.tmp / 'catalog'),
                   mock.patch.object(usage, 'MANAGED_SETTINGS', self.tmp / 'managed'),
                   mock.patch.dict(os.environ, {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': ''}),
                   mock.patch.object(usage, 'CODEX_TITLES', self.tmp / 'session_index.jsonl')]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, path, records, mode='w'):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, mode, encoding='utf-8') as stream:
            stream.write(''.join(json.dumps(r) + '\n' for r in records))

    def contexts(self, project=None):
        return usage.summarize(days=7, project=project)['contexts']

    def test_claude_last_main_request_and_compaction(self):
        transcript = self.claude / '-work-p' / 'c1.jsonl'
        self.write(transcript, [
            {'type': 'user', 'timestamp': stamp(30), 'sessionId': 'c1', 'message': {'role': 'user', 'content': 'hi'}},
            claude_call(29, 'm1', 5, 100_000, 2_000),
            claude_call(28, 'm1', 5, 100_000, 2_000),  # The same message logged once per content block.
            claude_call(27, 'm2', 3, 400_000, 10_000),
            claude_call(26, 's1', 1, 900_000, isSidechain=True),  # A subagent's request: not this context.
            'not json',
        ])
        transcript.write_text(transcript.read_text().replace('"not json"', 'not json'))
        [context] = self.contexts()
        self.assertEqual((context['agent'], context['session'], context['tokens'], context['window']),
                         ('claude', 'c1', 410_003, 1_000_000))
        self.assertEqual((context['compactions'], context['compacted']), (0, False))
        # Compaction: the old size is out of date until the next request reports one.
        self.write(transcript, [{'type': 'system', 'subtype': 'compact_boundary', 'timestamp': stamp(20),
                                 'compactMetadata': {'trigger': 'auto', 'preTokens': 410_003, 'postTokens': 9_000}}], 'a')
        [context] = self.contexts()
        self.assertEqual((context['compactions'], context['compacted']), (1, True))
        self.write(transcript, [claude_call(19, 'm3', 2, 30_000)], 'a')
        [context] = self.contexts()
        self.assertEqual((context['tokens'], context['compactions'], context['compacted']), (30_002, 1, False))
        # Spending is counted as before: each message once, the subagent's included.
        totals = usage.summarize(days=7)['agents']['claude']['today']
        self.assertEqual(totals['cache_read'], 1_430_000)

    def test_unattended_conversations_and_subagent_files_are_left_out(self):
        self.write(self.claude / '-work-p' / 'r.jsonl', [claude_call(5, 'r1', 1, 50_000, entrypoint='sdk-cli')])
        self.write(self.claude / '-work-p' / 'c1' / 'subagents' / 'agent-a.jsonl', [claude_call(5, 'a1', 1, 50_000)])
        self.write(self.codex / '2026' / 'rollout-exec.jsonl', codex_meta('x1', 'exec') + [codex_tokens(5, 50_000, 50_000)])
        self.write(self.codex / '2026' / 'rollout-sub.jsonl',
                   codex_meta('x2', {'subagent': {'other': 'guardian'}}) + [codex_tokens(5, 50_000, 50_000)])
        self.assertEqual(self.contexts(), [])

    def test_codex_window_and_compaction(self):
        rollout = self.codex / '2026' / 'rollout-a.jsonl'
        self.write(rollout, codex_meta('x1') + [codex_tokens(10, 200_000, 300_000), codex_tokens(9, 200_000, 300_000)])
        [context] = self.contexts()
        self.assertEqual((context['session'], context['tokens'], context['window'], context['model']),
                         ('x1', 200_000, 475_000, 'gpt-6.1-sol'))
        # Written the way Codex writes it (timestamp, ordinal, type first): its kept history is never decoded.
        with open(rollout, 'a', encoding='utf-8') as stream:
            stream.write(f'{{"timestamp":"{stamp(8)}","ordinal":7,"type":"compacted","payload":{{"message":"",'
                         '"replacement_history":[{"type":"message","role":"user","content":[]}]}}\n')
        # The same usage repeated after the compaction is no new request: it must not bring the old size back.
        self.write(rollout, [codex_tokens(7, 200_000, 300_000)], 'a')
        [context] = self.contexts()
        self.assertEqual((context['compactions'], context['compacted']), (1, True))
        self.write(rollout, [codex_tokens(6, 20_000, 320_000)], 'a')
        [context] = self.contexts()
        self.assertEqual((context['tokens'], context['compacted']), (20_000, False))

    def test_resumed_conversation_in_two_files(self):
        # Claude copies a resumed conversation's records into a new file; the one with the latest event wins.
        first = [claude_call(30, 'm1', 1, 400_000)]
        second = first + [{'type': 'system', 'subtype': 'compact_boundary', 'timestamp': stamp(20)}]
        for names in (('a', 'b'), ('b', 'a')):
            with self.subTest(order=names):
                shutil.rmtree(self.claude, ignore_errors=True)
                (self.tmp / 'cache.json').unlink(missing_ok=True)
                self.write(self.claude / '-work-p' / f'{names[0]}.jsonl', first)
                self.write(self.claude / '-work-p' / f'{names[1]}.jsonl', second)
                [context] = self.contexts()
                self.assertEqual((context['compacted'], context['compactions']), (True, 1))

    def test_newest_copy_wins_before_filters(self):
        # The newest copy is unattended or in another folder: the older interactive copy must not stand in for it.
        older = [claude_call(30, 'm1', 1, 400_000)]
        for newer in ([claude_call(10, 'm2', 1, 500_000, entrypoint='sdk-cli')],
                      [claude_call(10, 'm2', 1, 500_000, cwd=Q)]):
            for names in (('a', 'b'), ('b', 'a')):
                with self.subTest(newer=newer[0].get('entrypoint') or newer[0]['cwd'], order=names):
                    shutil.rmtree(self.claude, ignore_errors=True)
                    (self.tmp / 'cache.json').unlink(missing_ok=True)
                    self.write(self.claude / '-work-p' / f'{names[0]}.jsonl', older)
                    self.assertEqual(len(self.contexts(project=P)), 1)  # Shown until a newer copy exists.
                    self.write(self.claude / '-work-p' / f'{names[1]}.jsonl', older + newer)
                    self.assertEqual(self.contexts(project=P), [])

    def test_codex_compaction_is_never_decoded(self):
        for ordinal in (',"ordinal":7', ''):
            with self.subTest(ordinal=bool(ordinal)):
                line = (f'{{"timestamp":"{stamp(8)}"{ordinal},"type":"compacted","payload":{{"message":"",'
                        '"replacement_history":[]}}').encode()
                entry = {}
                with mock.patch.object(usage.json, 'loads', side_effect=AssertionError('decoded')):
                    usage.parse_codex([line], entry)
                self.assertEqual(entry['context']['compactions'], 1)

    def test_resumed_interactively_after_print_mode(self):
        transcript = self.claude / '-work-p' / 'c1.jsonl'
        self.write(transcript, [claude_call(10, 'm1', 1, 1000, entrypoint='sdk-cli')])
        self.assertEqual(self.contexts(), [])
        self.write(transcript, [claude_call(5, 'm2', 1, 2000)], 'a')
        self.assertEqual([c['tokens'] for c in self.contexts()], [2001])

    def test_window_unknown_or_exceeded_project_filter_and_age(self):
        self.write(self.claude / '-work-p' / 'a.jsonl', [claude_call(5, 'a1', 1, 50_000, model='future-model')])
        self.write(self.claude / '-work-p' / 'b.jsonl',
                   [claude_call(4, 'b1', 1, 300_000, model='claude-haiku-4-5', sessionId='b')])
        self.write(self.claude / '-work-q' / 'c.jsonl', [claude_call(3, 'c1', 1, 10, sessionId='c', cwd=Q)])
        self.write(self.claude / '-work-p' / 'd.jsonl', [claude_call(60 * 30, 'd1', 1, 10, sessionId='d')])
        windows = {c['session']: c['window'] for c in self.contexts()}
        # No window for an unknown model.
        # b passed its listed 200k, so the next known size is used.
        self.assertEqual(windows, {'c1': None, 'b': 1_000_000, 'c': 1_000_000})
        self.assertEqual({c['session'] for c in self.contexts(project=P)}, {'c1', 'b'})

    def test_claude_auto_compact_window(self):
        project = self.tmp / 'proj'
        (project / '.claude').mkdir(parents=True)
        self.write(self.claude / '-proj' / 'c1.jsonl', [claude_call(5, 'm1', 1, 300_000, cwd=str(project))])
        shown = lambda: [(c['window'], c['auto_compact']) for c in self.contexts()]
        put = lambda path, data: path.write_text(json.dumps(data))
        config, user = self.tmp / 'none.json', self.tmp / 'settings.json'
        local, shared = project / '.claude' / 'settings.local.json', project / '.claude' / 'settings.json'
        # Nothing set and no tuned size known: the model's window.
        self.assertEqual(shown(), [(1_000_000, None)])
        # Claude Code showed its "Autocompact now defaults to 400k" notice: auto is ~400k on 1M models only.
        put(config, {'lowerAutoWindowAskedOf': ['account']})
        self.assertEqual(shown(), [(400_000, 'tuned')])
        self.assertEqual(usage.compact_window('claude-haiku-4-5', None), (None, None))
        # A tuned size Claude Code caches for the model wins over that guess.
        put(config, {'lowerAutoWindowAskedOf': ['a'], 'autoCompactWindowsCache': {'claude-opus-5-5': {'default': 350_000}}})
        self.assertEqual(shown(), [(350_000, 'tuned')])
        # /autocompact's per-model choice beats the general setting in the same file; the canonical key beats [1m].
        put(user, {'autoCompactWindow': 200_000,
                   'modelSettings': {'claude-opus-5-5[1m]': {'autoCompactWindow': 300_000},
                                     'claude-opus-5-5': {'autoCompactWindow': 500_000}}})
        self.assertEqual(shown(), [(500_000, 'set')])
        # Settings take numbers only: a "600k" string is ignored, so the general 200k applies (passed: bar full).
        put(user, {'autoCompactWindow': 200_000, 'modelSettings': {'claude-opus-5-5': {'autoCompactWindow': '600k'}}})
        self.assertEqual(shown(), [(200_000, 'set')])
        # The project beats the user; its per-model "auto" ends the search at the tuned size.
        put(shared, {'modelSettings': {'claude-opus-5-5': {'autoCompactWindow': 'auto'}}})
        self.assertEqual(shown(), [(350_000, 'tuned')])
        # "Keep 1M" (1M is the model's window): no auto-compact window of its own.
        put(local, {'modelSettings': {'claude-opus-5-5': {'autoCompactWindow': 1_000_000}}})
        self.assertEqual(shown(), [(1_000_000, None)])
        # The environment variable beats every setting, also from a settings file's env; under 100k counts as 100k.
        with mock.patch.dict(os.environ, {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '450k'}):
            self.assertEqual(shown(), [(450_000, 'set')])
        put(user, {'env': {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '250'}})
        self.assertEqual(usage.compact_window('claude-opus-5-5', str(project)), (100_000, 'set'))
        # A set window the conversation passed stays (the bar is full); a tuned one passed was a wrong guess.
        self.assertEqual(shown(), [(100_000, 'set')])
        put(user, {}), put(local, {})
        put(config, {'lowerAutoWindowAskedOf': ['a'], 'autoCompactWindowsCache': {'claude-opus-5-5': 250_000}})
        self.assertEqual(shown(), [(1_000_000, None)])
        # Auto-compaction turned off (/config, settings or environment): the model's window.
        put(config, {'lowerAutoWindowAskedOf': ['a'], 'autoCompactEnabled': False})
        self.assertEqual(shown(), [(1_000_000, None)])
        put(config, {'lowerAutoWindowAskedOf': ['a']})
        with mock.patch.dict(os.environ, {'DISABLE_AUTO_COMPACT': '1'}):
            self.assertEqual(shown(), [(1_000_000, None)])
        put(user, {'autoCompactEnabled': False})
        self.assertEqual(shown(), [(1_000_000, None)])
        put(user, {})
        self.assertEqual(shown(), [(400_000, 'tuned')])

    def test_auto_compact_env_managed_and_aliases(self):
        put = lambda path, data: (path.parent.mkdir(parents=True, exist_ok=True), path.write_text(json.dumps(data)))
        window = lambda: usage.compact_window('claude-opus-5-5', None)
        # Settings' env replaces the inherited variable, both ways.
        put(self.tmp / 'settings.json', {'env': {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '600k', 'DISABLE_AUTO_COMPACT': '0'}})
        with mock.patch.dict(os.environ, {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '200k', 'DISABLE_AUTO_COMPACT': '1'}):
            self.assertEqual(window(), (600_000, 'set'))
        # Managed settings beat the user's, merged with their drop-ins: the model's 300k beats a drop-in's general 200k.
        managed = self.tmp / 'managed'
        put(managed / 'managed-settings.json', {'modelSettings': {'claude-opus-5-5': {'autoCompactWindow': 300_000}}})
        put(managed / 'managed-settings.d' / '10-team.json', {'autoCompactWindow': 200_000})
        put(managed / 'managed-settings.d' / '.hidden.json', {'modelSettings': {'claude-opus-5-5': {'autoCompactWindow': 'x'}}})
        put(self.tmp / 'settings.json', {'autoCompactWindow': 500_000})
        self.assertEqual(window(), (300_000, 'set'))
        put(managed / 'managed-settings.d' / '20-later.json', {'modelSettings': {'claude-opus-5-5': {'effortLevel': 'high'}}})
        self.assertEqual(window(), (300_000, 'set'))  # Nested objects merge: the window stays.
        shutil.rmtree(managed)
        # A canonical entry without a window does not hide an alias entry that has one.
        put(self.tmp / 'settings.json', {'modelSettings': {'claude-opus-5-5': {'effortLevel': 'high'},
                                                           'claude-opus-5-5[1m]': {'autoCompactWindow': 600_000},
                                                           'claude-opus-5-5-20261101': {'autoCompactWindow': 300_000}}})
        self.assertEqual(window(), (600_000, 'set'))  # Among aliases, the first in the file.
        # Managed drop-ins apply in case-sensitive name order on every system: "B…" before "a…".
        put(managed / 'managed-settings.d' / 'a-team.json', {'autoCompactWindow': 250_000})
        put(managed / 'managed-settings.d' / 'B-policy.json', {'autoCompactWindow': 350_000})
        self.assertEqual(window(), (250_000, 'set'))

    def test_auto_compact_bad_input_and_reads(self):
        # Damaged or odd values are ignored, never break the report.
        for value in ('1e400', '9' * 400, 'nan', 'lots', '-5', '0', None, 7):
            self.assertIsNone(usage.env_window(value), value)
        for value in (float('nan'), float('inf'), 1e400, 50_000, 400_000.5, True, '500k', 'auto', [1], 10 ** 30):
            self.assertIsNone(usage.setting_window(value), value)
        self.assertEqual(usage.setting_window('auto', per_model=True), 'auto')
        self.assertEqual([usage.env_window(v) for v in ('1M', ' 200K ', '99k', '4e5', '400_000', '2e15', '400.0009k')],
                         [1_000_000, 200_000, 100_000, 400_000, 400_000, 2 * 10 ** 15, 400_001])
        self.assertEqual(usage.setting_window(5_000_000), 5_000_000)  # Above the model's window: capped to it later.
        for config in ([1, 2], 'text', {'autoCompactWindowsCache': [1], 'lowerAutoWindowAskedOf': None},
                       {'autoCompactWindowsCache': {'claude-opus-5-5': '400k'}}):
            (self.tmp / 'none.json').write_text(json.dumps(config))
            (self.tmp / 'settings.json').write_text(json.dumps({'modelSettings': [1], 'env': 'x',
                                                                'autoCompactWindow': 1e300}))
            self.assertEqual(usage.compact_window('claude-opus-5-5', str(self.tmp)), (None, None))
        # Each settings file is read once per report, however many conversations.
        for n in range(3):
            self.write(self.claude / '-p' / f'c{n}.jsonl', [claude_call(5, f'm{n}', 1, 1000, sessionId=f's{n}')])
        reads = []
        real = usage.read_json
        with mock.patch.object(usage, 'read_json', lambda path, default=None: reads.append(path) or real(path, default)):
            self.assertEqual(len(self.contexts()), 3)
        settings = [path for path in reads if 'settings' in str(path)]  # (Plan limits read ~/.claude.json apart.)
        self.assertTrue(settings)
        self.assertEqual(len(settings), len(set(settings)))

    def test_chat_titles(self):
        # Claude: the generated title, replaced by one the user gave; Codex: its index, where later lines are renames.
        self.write(self.claude / '-work-p' / 'c1.jsonl', [
            claude_call(10, 'm1', 1, 1000), {'type': 'ai-title', 'aiTitle': 'Generated', 'sessionId': 'c1'}])
        self.assertEqual([c['title'] for c in self.contexts()], ['Generated'])
        self.write(self.claude / '-work-p' / 'c1.jsonl', [{'type': 'custom-title', 'customTitle': ' Mine ', 'sessionId': 'c1'},
                                                          {'type': 'ai-title', 'aiTitle': 'Newer', 'sessionId': 'c1'}], 'a')
        self.assertEqual([c['title'] for c in self.contexts()], ['Mine'])
        self.write(self.codex / '2026' / 'rollout-a.jsonl', codex_meta('x1') + [codex_tokens(5, 2000, 2000)])
        self.write(self.tmp / 'session_index.jsonl', [{'id': 'x1', 'thread_name': 'First'}, {'id': 'x1', 'thread_name': 'Renamed'}])
        report = usage.summarize(days=7, project=P)
        self.assertEqual({c['session']: c['title'] for c in report['contexts']}, {'c1': 'Mine', 'x1': 'Renamed'})
        self.assertEqual(report['titles'], {'c1': 'Mine', 'x1': 'Renamed'})
        self.assertEqual(usage.summarize(days=7, project=Q)['titles'], {})

    def test_titles_agree_across_copies_in_any_order(self):
        older = [claude_call(30, 'm1', 1, 1000), {'type': 'ai-title', 'aiTitle': 'Old name', 'sessionId': 'c1'}]
        newer = older + [claude_call(10, 'm2', 1, 2000), {'type': 'ai-title', 'aiTitle': 'New name', 'sessionId': 'c1'}]
        renamed = older + [{'type': 'custom-title', 'customTitle': 'Mine', 'sessionId': 'c1'}]  # A rename, no request.
        for second, expected in ((newer, 'New name'), (renamed, 'Mine')):
            for names in (('a', 'b'), ('b', 'a')):
                with self.subTest(expected=expected, order=names):
                    shutil.rmtree(self.claude, ignore_errors=True)
                    (self.tmp / 'cache.json').unlink(missing_ok=True)
                    self.write(self.claude / '-work-p' / f'{names[0]}.jsonl', older)
                    self.write(self.claude / '-work-p' / f'{names[1]}.jsonl', second)
                    report = usage.summarize(days=7, project=P)
                    self.assertEqual(([c['title'] for c in report['contexts']], report['titles']), ([expected], {'c1': expected}))

    def test_title_goes_with_its_transcript(self):
        transcript = self.claude / '-work-p' / 'c1.jsonl'
        self.write(transcript, [claude_call(10, 'm1', 1, 1000), {'type': 'ai-title', 'aiTitle': 'Private', 'sessionId': 'c1'}])
        self.assertEqual(usage.summarize(days=7)['titles'], {'c1': 'Private'})
        if os.name != 'nt':
            self.assertEqual((self.tmp / 'cache.json').stat().st_mode & 0o777, 0o600)
        transcript.unlink()
        report = usage.summarize(days=7)
        self.assertEqual(report['titles'], {})
        self.assertNotIn('Private', (self.tmp / 'cache.json').read_text())
        self.assertEqual(report['agents']['claude']['today']['cache_read'], 1000)  # The numbers stay.

    def test_damaged_codex_index(self):
        self.write(self.codex / '2026' / 'rollout-a.jsonl', codex_meta('x1') + [codex_tokens(5, 2000, 2000)])
        (self.tmp / 'session_index.jsonl').write_bytes(
            b'\xff\xfe not utf-8\n{"id": ["x1"], "thread_name": "list id"}\n{"id": "x1", "thread_name": 7}\n[1]\n'
            b'{"id": "x1", "thread_name": "Good"}\n{"id": "x1", "thread_na')
        report = usage.summarize(days=7)
        self.assertEqual((report['titles'], report['agents']['codex']['today']['input']), ({'x1': 'Good'}, 2000))

    def test_new_model_gets_the_lower_auto_window(self):
        # Reported with Opus 5.6: 204k tokens without a limit, a bar or a warning, as the model was not in the table.
        files = {usage.CLAUDE_CONFIG: {'lowerAutoWindowAskedOf': ['a']}}
        context = {'model': 'claude-opus-5-6', 'tokens': 204_000, 'cwd': None}
        with mock.patch.dict(usage.os.environ, {}, clear=True):
            self.assertEqual(usage.shown_window('claude', context, lambda path, default: files.get(path, default)),
                             (400_000, 'tuned'))
            self.assertEqual(usage.shown_window('claude', context, lambda path, default: default), (1_000_000, None))

    def test_claude_window_table(self):
        for model in ('claude-opus-5-6', 'claude-sonnet-5-6', 'claude-fable-5-2', 'claude-mythos-5-2'):
            self.assertEqual(usage.CLAUDE_WINDOWS.get(model), 1_000_000)  # Listed, not only estimated.
        for model, size in {'claude-haiku-4-5': 200_000, 'claude-sonnet-4-5-20250929': 200_000,
                            'claude-sonnet-5-5': 1_000_000, 'claude-haiku-5-5': 1_000_000,
                            'claude-sonnet-4-20250514': 200_000,
                            # Not listed: like the closest older version of the family.
                            'claude-opus-5-99': 1_000_000, 'claude-opus-6-20270101': 1_000_000,
                            'claude-opus-4-9': 1_000_000, 'claude-haiku-4-6': 200_000,
                            # Nothing older of that family is known.
                            'claude-opus-3': None, 'claude-novel-6': None, 'claude-opus-unrecognized': None,
                            'gpt-6.1-sol': None, None: None}.items():
            self.assertEqual(usage.claude_window(model), size, model)

    def catalog(self, name, fetched, windows):
        path = self.tmp / 'catalog' / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({'fetchedAt': fetched, 'catalog': {'config': {'models': [
            {'id': model, 'runtime': {'max_input_tokens': size}} for model, size in windows.items()]}}}))

    def test_claude_window_from_claude_codes_model_list(self):
        # The newest list wins, whatever the file names; the list beats the table; its models count as known versions.
        self.catalog('a.json', 200, {'claude-novel-6': 2_000_000, 'claude-haiku-4-5-20251001': 300_000})
        self.catalog('b.json', 100, {'claude-novel-6': 500_000, 'claude-opus-7': 3_000_000})
        for model, size in {'claude-novel-6': 2_000_000, 'claude-novel-6-1': 2_000_000, 'claude-haiku-4-5': 300_000,
                            'claude-opus-7': 3_000_000, 'claude-opus-5-6': 1_000_000}.items():
            self.assertEqual(usage.claude_window(model), size, model)

    def test_damaged_model_list(self):
        self.catalog('bad-sizes.json', 'x', {'claude-opus-5-6': '1M', 'claude-opus-5-5': True, 'claude-opus-5': -1})
        for name, text in {'a': '{', 'b': '[]', 'c': '{"catalog": null}', 'd': '{"catalog": {"config": {"models": 5}}}',
                           'e': '{"catalog": {"config": {"models": [1, null, {}, {"runtime": 3}]}}}'}.items():
            (self.tmp / 'catalog' / f'{name}.json').write_text(text)
        (self.tmp / 'catalog' / 'f.json').write_text('[' * 100_000)
        self.catalog('g.json', 1, {'claude-opus-5\n-6': 5, '': 5})
        self.assertEqual(usage.catalog_windows(), {})
        self.assertEqual(usage.claude_window('claude-opus-5-6'), 1_000_000)

    def test_list_without_a_valid_date_is_the_oldest(self):
        self.catalog('a.json', 200, {'claude-novel-6': 2_000_000})
        self.catalog('b.json', float('nan'), {'claude-novel-6': 1})
        self.catalog('c.json', 100, {'claude-novel-6': 2})
        self.catalog('d.json', True, {'claude-novel-6': 3})
        self.assertEqual(usage.claude_window('claude-novel-6'), 2_000_000)

    def test_passed_window_steps_up_to_the_next_known_size(self):
        self.catalog('a.json', 1, {'claude-novel-6': 300_000, 'claude-novel-7': 2_000_000})
        shown = lambda model, tokens: usage.shown_window('claude', {'model': model, 'tokens': tokens, 'cwd': None})[0]
        self.assertEqual(shown('claude-haiku-4-5', 204_000), 300_000)
        self.assertEqual(shown('claude-opus-5-6', 1_100_000), 2_000_000)
        self.assertIsNone(shown('claude-opus-5-6', 2_100_000))

    def test_passed_estimate_does_not_hide_the_configured_window(self):
        context = {'model': 'claude-haiku-4-6', 'tokens': 204_000, 'cwd': None}
        self.assertEqual(usage.shown_window('claude', context), (1_000_000, None))
        (self.tmp / 'settings.json').write_text('{"autoCompactWindow": 400000}')
        self.assertEqual(usage.shown_window('claude', context), (400_000, 'set'))
        (self.tmp / 'settings.json').unlink()
        (self.tmp / 'none.json').write_text('{"autoCompactWindowsCache": {"claude-haiku-4-6": 400000}}')
        self.assertEqual(usage.shown_window('claude', context), (400_000, 'tuned'))
        (self.tmp / 'none.json').write_text('{"lowerAutoWindowAskedOf": ["a"]}')
        self.assertEqual(usage.shown_window('claude', context), (400_000, 'tuned'))


if __name__ == '__main__':
    unittest.main()
