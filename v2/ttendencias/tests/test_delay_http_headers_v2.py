import importlib.util
import pathlib
import unittest
from unittest.mock import patch, MagicMock

path = pathlib.Path(__file__).resolve().parents[1] / "delay_guard_v2.py"
spec = importlib.util.spec_from_file_location("delay_guard_v2", path)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

class DelayHttpHeaders(unittest.TestCase):
    def test_explicit_user_agent_for_all_actions(self):
        for action in ("poll", "lease", "release"):
            with patch.object(guard, "urlopen") as opener:
                opener.return_value.__enter__.return_value.read.return_value = b'{"state":"READY"}'
                guard.call("test-token", {"action": action})
                req = opener.call_args.args[0]
                self.assertEqual(req.get_header("User-agent"), "TTActualidadV2-RE-Poll")
                self.assertEqual(req.get_method(), "POST")
                self.assertEqual(req.get_header("Authorization"), "Bearer test-token")

if __name__ == "__main__":
    unittest.main()
