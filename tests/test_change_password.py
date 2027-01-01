"""Run: python3 tests/test_change_password.py"""
import contextlib
import io
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import change_password as c

ENV = "QWEN_TOKEN=old-old\nQWEN_PORT=8000\n"
CONF = "# Pick a long codertoken: it is a lock\ncodertoken=old-old\nmodel=a|b=c\n"
GOOD = "Fresh-password_2027"


def run(*typed, restart=0):
    with tempfile.TemporaryDirectory() as d:
        env, conf = pathlib.Path(d, "env"), pathlib.Path(d, "conf")
        env.write_text(ENV), conf.write_text(CONF)
        answers, calls, out = list(typed), [], io.StringIO()
        c.PLACES = [(env, "QWEN_TOKEN"), (conf, "codertoken")]
        c.getpass.getpass = lambda prompt: answers.pop(0)
        c.subprocess.run = lambda cmd: calls.append(cmd) or type("R", (), {"returncode": restart})
        with contextlib.redirect_stdout(out):
            code = c.main()
        assert not [t for t in typed if t and t in out.getvalue()], "the password was printed"
        assert sorted(os.listdir(d)) == ["conf", "env"], "a temporary file was left"
        return code, env.read_text(), conf.read_text(), env.stat().st_mode & 0o777, calls


code, env, conf, mode, calls = run(GOOD, GOOD)
assert code == 0 and mode == 0o600 and len(calls) == 1
assert env == ENV.replace("old-old", GOOD) and conf == CONF.replace("old-old", GOOD)
for typed in [("short",), ("has spaces in it ok",), ("quote'quote'quote'",), (GOOD, GOOD + "x")]:
    code, env, conf, _, calls = run(*typed)
    assert code == 1 and (env, conf) == (ENV, CONF) and not calls, typed
assert run(GOOD, GOOD, restart=1)[0] == 1
assert c.with_value("a=1", "codertoken", "x") == "a=1\ncodertoken=x\n"
print("all checks passed")
