import json
import os
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd, **kwargs):
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False, **kwargs)


def test_clock_check_parses_chrony_and_enforces_50ms(tmp_path):
    script = ROOT / "deploy" / "check_clock.sh"
    data = tmp_path / "data"
    fake = tmp_path / "chronyc"
    fake.write_text(textwrap.dedent("""\
        #!/bin/bash
        cat <<'EOF'
        Stratum         : 3
        System time     : 0.012 seconds slow of NTP time
        Leap status     : Normal
        EOF
        """))
    fake.chmod(0o755)
    env = {**os.environ, "CHRONYC": str(fake), "DATA_DIR": str(data), "CLOCK_MAX_OFFSET_MS": "50"}
    good = run(["bash", str(script)], env=env)
    assert good.returncode == 0, good.stderr
    row = json.loads((data / "logs" / "clock.jsonl").read_text().splitlines()[-1])
    assert row["ok"] is True
    assert row["offset_ms"] == 12

    fake.write_text(textwrap.dedent("""\
        #!/bin/bash
        cat <<'EOF'
        Stratum         : 3
        System time     : 0.080 seconds fast of NTP time
        Leap status     : Normal
        EOF
        """))
    bad = run(["bash", str(script)], env=env)
    assert bad.returncode == 1
    row = json.loads((data / "logs" / "clock.jsonl").read_text().splitlines()[-1])
    assert row["ok"] is False
    assert row["offset_ms"] == 80

    fake.write_text(textwrap.dedent("""\
        #!/bin/bash
        cat <<'EOF'
        Stratum         : 2
        System time     : 40 microseconds slow of NTP time
        Leap status     : Not synchronised
        EOF
        """))
    leap = run(["bash", str(script)], env=env)
    assert leap.returncode == 1


def test_rotate_gzips_sealed_days_and_keeps_today(tmp_path):
    data = tmp_path / "data"
    (data / "h1").mkdir(parents=True)
    (data / "logs").mkdir()
    today = subprocess.check_output(["date", "-u", "+%Y-%m-%d"], text=True).strip()
    old = data / "h1" / "2020-01-01.rest.jsonl"
    live = data / "h1" / f"{today}.rest.jsonl"
    old.write_text('{"kind":"spot"}\n' * 50)
    live.write_text('{"kind":"spot"}\n')
    env = {**os.environ, "DATA_DIR": str(data), "RETAIN_DAYS": "3650"}
    result = run(["bash", str(ROOT / "deploy" / "rotate.sh")], env=env)
    assert result.returncode == 0, result.stderr
    assert not old.exists()
    assert Path(str(old) + ".gz").is_file()
    assert live.read_text().startswith("{")


def test_health_script_writes_status(tmp_path):
    data = tmp_path / "data"
    (data / "h1").mkdir(parents=True)
    (data / "h13").mkdir()
    (data / "logs").mkdir()
    (data / "h1" / "status.json").write_text("{}")
    (data / "h13" / "alive.json").write_text("{}")
    (data / "h13" / "installed_at").write_text(f"{__import__('time').time()}\n")
    (data / "logs" / "clock.jsonl").write_text(json.dumps({"ok": True, "offset_ms": 1.0}) + "\n")
    env = {**os.environ, "DATA_DIR": str(data), "SYSTEMCTL": "/bin/false", "HEALTH_PYTHON": sys.executable}
    result = run(["bash", str(ROOT / "deploy" / "health.sh")], env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    status = json.loads((data / "health" / "status.json").read_text())
    assert status["ok"] is True
    assert "h13_coverage" in status


def test_backup_skips_when_unconfigured_and_pushes_summaries_only(tmp_path):
    data = tmp_path / "data"
    (data / "h1").mkdir(parents=True)
    (data / "logs").mkdir()
    (data / "h1" / "secret-looking.jsonl").write_text("RAW-CAPTURE\n")
    env_file = tmp_path / "backup.env"
    bare = tmp_path / "status.git"
    key = tmp_path / "deploy-key"
    key.write_text("SECRETKEYMATERIAL\n")
    key.chmod(0o600)
    subprocess.check_call(["git", "init", "--bare", str(bare)])
    env_file.write_text(
        "BACKUP_REMOTE=\n"
        "STATUS_GIT_PUSH=1\n"
        f"STATUS_GIT_REMOTE={bare}\n"
        f"STATUS_DEPLOY_KEY={key}\n"
        f"DATA_DIR={data}\n"
    )
    env_file.chmod(0o600)
    env = {**os.environ, "BACKUP_ENV": str(env_file), "DATA_DIR": str(data), "HEALTH_PYTHON": sys.executable, "SYSTEMCTL": "/bin/false"}
    result = run(["bash", str(ROOT / "deploy" / "backup.sh")], env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SECRETKEYMATERIAL" not in result.stdout + result.stderr
    listing = subprocess.check_output(["git", "--git-dir", str(bare), "ls-tree", "-r", "data/collector-status"], text=True)
    assert ".json.gz" in listing
    assert "secret-looking" not in listing
    assert "RAW-CAPTURE" not in listing


def test_bootstrap_dry_run_and_scanner_duration():
    result = run(["bash", str(ROOT / "deploy" / "bootstrap.sh"), "--dry-run"])
    assert result.returncode == 0, result.stdout + result.stderr
    text = result.stdout
    assert "useradd" in text and "pr" in text
    assert "chrony" in text
    assert "swap" in text
    assert "9298767" in text
    help_text = run([sys.executable, "-m", "scanner.scan", "watch", "--help"])
    assert help_text.returncode == 0
    assert "--duration" in help_text.stdout


def test_wrapper_help_against_this_checkout():
    env = {**os.environ, "PR_REPO": str(ROOT), "PR_RATE_STATE": "/tmp/pr-rate-test-does-not-need-to-exist"}
    result = run([sys.executable, str(ROOT / "recorder_h1" / "run_h1_box.py"), "--help"], env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "--settlement-timeout" in result.stdout + result.stderr


def test_scripts_are_executable():
    for name in ("bootstrap.sh", "check_clock.sh", "health.sh", "backup.sh", "rotate.sh", "uninstall.sh", "run-scanner.sh"):
        mode = (ROOT / "deploy" / name).stat().st_mode
        assert mode & stat.S_IXUSR, name
    assert (ROOT / "recorder_h1" / "supervise_h1.sh").stat().st_mode & stat.S_IXUSR
