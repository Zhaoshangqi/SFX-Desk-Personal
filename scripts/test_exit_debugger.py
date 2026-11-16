import unittest
from pathlib import Path
import json
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from exit_debugger import commands, eligible, monitor


class ExitDebuggerTests(unittest.TestCase):
    def test_only_exact_owned_formal_worker_is_eligible(self):
        executable = 'F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker/sfx-worker.exe'
        self.assertTrue(eligible(executable, 123, executable, 123))
        self.assertFalse(eligible(executable, 321, executable, 123))
        self.assertFalse(eligible('E:/other/sfx-worker.exe', 123, executable, 123))

    def test_exit_capture_is_small_local_and_detaches(self):
        command = commands(Path('E:/diagnostic-test/worker.dmp'))
        self.assertIn('ntdll!RtlExitUserProcess', command)
        self.assertIn('ntdll!NtTerminateProcess', command)
        self.assertIn('~* kp', command)
        self.assertIn('.dump /m ', command)
        self.assertNotIn('/ma', command)
        self.assertIn('qd', command)
        self.assertNotIn('http', command)
        self.assertTrue(command.endswith('g'))

    def test_reject_debugger_command_injection_in_path(self):
        with self.assertRaises(ValueError):
            commands(Path('E:/diagnostic-test/invalid;command.dmp'))

    def test_monitor_finishes_when_owned_desktop_closes(self):
        desktop = Path('E:/diagnostic-test/desktop.exe')
        owner = SimpleNamespace(pid=456, info={'exe': str(desktop)}, is_running=lambda: False)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'output'
            with patch('exit_debugger.psutil.process_iter', side_effect=[[owner], []]), patch('exit_debugger.time.sleep'):
                monitor(Path('cdb.exe'), output, desktop)
            self.assertEqual(json.loads((output / 'status.json').read_text())['state'], 'desktop_closed')


if __name__ == '__main__':
    unittest.main()
