import concurrent.futures
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fx_claude_protocol as protocol
import fx_claude_windows as launcher
from fx_windows_job import Job


_original_job_start = Job.start
_claude_mock = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
event = json.load(sys.stdin.buffer)
assert "--tools" in args and args[args.index("--tools") + 1] == ""
assert "--safe-mode" in args and "--no-session-persistence" in args
assert Path(args[args.index("--system-prompt-file") + 1]).parent == Path.cwd()
turn = json.loads(event["message"]["content"][0]["text"])[-1]["content"]
print(json.dumps({"type":"result","subtype":"success","result":turn,
                  "usage":{"input_tokens":2,"output_tokens":1}}))
'''
_fx_mock = r'''
import http.client, json, os, sys
from pathlib import Path
port = int(os.environ["FX_LAB_CLAUDE_PORT"])
token = os.environ["FX_LAB_CLAUDE_BRIDGE_KEY"]
value, result_path = sys.argv[1:]
assert os.environ["FX_PROVIDER"] == "claude-code"
assert os.environ["FX_MODEL"] == "claude-code"
body = json.dumps({"model":"claude-code","messages":[{"role":"user","content":value}]})
for key in ["bogus",token]:
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    client.request("POST","/v1/chat/completions",body=body,
                 headers={"Content-Type":"application/json","Authorization":"Bearer "+key})
    resp = client.getresponse()
    data = json.loads(resp.read())
    client.close()
    if key == "bogus":
        assert resp.status == 401
    else:
        assert resp.status == 200 and data["choices"][0]["message"]["content"] == value
import hashlib
Path(result_path).write_text(json.dumps([port,hashlib.sha256(token.encode()).hexdigest()]))
'''


class WindowsBridgeTests(unittest.TestCase):
    def test_isolated_concurrent_launches(self):
        config = {"providers": {"claude-code": {"base_url": launcher.SENTINEL,
                  "protocol": "openai-chat-completions",
                  "auth": {"type": "bearer", "env": launcher.KEY_ENV}}}}
        def fake(job, args, **kw):
            return _original_job_start(job, [sys.executable, "-c", _claude_mock, *args[1:]], **kw)
        with tempfile.TemporaryDirectory() as folder, patch.object(Job, "start", fake):
            profile = Path(folder)
            settings = (profile / "settings.json")
            settings.write_text(json.dumps(config))
            before = settings.read_bytes()
            def run_client(index):
                result_file = profile / f"result-{index}.json"
                code = launcher.launch(Path(sys.executable), ["-c", _fx_mock, f"hi {index}", str(result_file)],
                                       profile, sys.executable)
                self.assertEqual(code, 0)
                return json.loads(result_file.read_bytes())
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                one, two = pool.map(run_client, [1, 2])
            self.assertNotEqual(one[0], two[0])
            self.assertNotEqual(one[1], two[1])
            self.assertEqual(before, settings.read_bytes())

    def test_refuse_external_endpoint(self):
        config = {"providers": {"claude-code": {"base_url": "https://example.invalid/v1",
                  "protocol": "openai-chat-completions",
                  "auth": {"type": "bearer", "env": launcher.KEY_ENV}}}}
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder)
            (profile / "settings.json").write_text(json.dumps(config))
            with self.assertRaises(ValueError):
                launcher._check_settings(profile)

    def test_job_cancellation_reaps_descendants(self):
        leaf = "import time; time.sleep(60)"
        spawn_tree = ("import pathlib, subprocess, sys, time; "
                      "p = subprocess.Popen([sys.executable, '-c', sys.argv[2]]); "
                      "pathlib.Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)")
        with tempfile.TemporaryDirectory() as folder:
            pid_path = Path(folder, "pid")
            deadline = time.monotonic() + 10
            with self.assertRaises(InterruptedError):
                protocol._run([sys.executable, "-c", spawn_tree, str(pid_path), leaf], b"", folder,
                              lambda: pid_path.exists() or time.monotonic() >= deadline)
            self.assertTrue(pid_path.is_file())
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenProcess(0x00100000, False, int(pid_path.read_text()))
            if handle:
                try:
                    self.assertEqual(kernel.WaitForSingleObject(handle, 2000), 0)
                finally:
                    kernel.CloseHandle(handle)
            else:
                self.assertEqual(ctypes.get_last_error(), 87)  # process already gone


if __name__ == "__main__":
    unittest.main()
