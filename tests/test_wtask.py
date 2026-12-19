import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SessionContext(unittest.TestCase):
    def test_every_profile_leads_to_the_handoff_commands(self):
        """The shared core points at FLEET.md; the local-model profile carries the commands itself."""
        section = lambda name: (ROOT / name).read_text().split('## Rosenkreuz', 1)[1].split('\n## ', 1)[0]
        self.assertIn('intake submit --id', section('FLEET.md'))
        self.assertIn('intake submit --id', section('principles/AGENTS.local-model.md'))
        core = (ROOT / 'principles/AGENTS.md').read_text()
        self.assertIn('intake list', core)
        self.assertIn('FLEET.md`, under Rosenkreuz', core)

    def test_local_context_does_not_replace_tasks(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            env = dict(os.environ, HOME=d, XDG_STATE_HOME=d, PATH=d + ':' + os.environ['PATH'])
            task = home / 'dev/weft/scripts/weft/wtask'
            task.parent.mkdir(parents=True)
            task.write_text('#!/bin/sh\necho "TASKS $*"\n')
            task.chmod(0o700)
            rk = home / 'rk'
            rk.write_text('#!/bin/sh\ntest "$*" = "intake brief" || exit 2\necho "$REPLY_JSON"\n')
            rk.chmod(0o700)

            def run(arg='brief'):
                return subprocess.check_output([ROOT / 'tools/wtask', arg], env=env, text=True)

            self.assertEqual(run(), 'TASKS brief\n')
            (home / 'rosenkreuz').mkdir()
            (home / 'rosenkreuz/projects.json').write_text('{}')
            env['REPLY_JSON'] = 'null'
            self.assertEqual(run(), 'TASKS brief\n')
            env['REPLY_JSON'] = json.dumps(dict(project='demo', active=1, pending_integration=2))
            self.assertIn('RK demo | 1 active | 2 pending_integration', run())
            self.assertTrue(run().endswith('TASKS brief\n'))
            self.assertEqual(run('list'), 'TASKS list\n')
            self.assertNotIn('RK dashboard', run())
            env['REPLY_JSON'] = json.dumps(dict(project='demo', active=0, pending_integration=0,
                                                dashboard_console=True))
            self.assertIn('rk -p demo ask', run())
            self.assertIn('rk -p demo report', run())
            self.assertNotIn('--document', run())
            env['REPLY_JSON'] = json.dumps(dict(json.loads(env['REPLY_JSON']), dashboard_reports=True))
            self.assertIn("--recommend 'next action' --document docs/report.md", run())
            self.assertTrue(run().endswith('TASKS brief\n'))
            self.assertIn('report --from-json', run())
            env['REPLY_JSON'] = 'broken'
            self.assertIn('unavailable', run())
            self.assertTrue(run().endswith('TASKS brief\n'))
