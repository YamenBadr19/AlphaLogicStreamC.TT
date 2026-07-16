"""
gitlab_sync.py — Push updates to GitLab repository
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Uses GITLAB_TOKEN env var.

USAGE:
  python gitlab_sync.py "feat: add news API and multi-format parser"
"""

import os
import sys
import subprocess
import logging

logger = logging.getLogger("gitlab_sync")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

GITLAB_TOKEN = os.environ.get("GITLAB_TOKEN", "")
REMOTE_URL_TEMPLATE = "https://oauth2:{token}@gitlab.com/YamenBadr19/AlphaLogicStreamC.TT.git"


def _run(cmd: list[str], cwd: str = None) -> tuple[int, str, str]:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def push_to_gitlab(commit_message: str, branch: str = "main") -> bool:
    """
    Stage all changes, commit, and push to GitLab.
    Returns True on success.
    """
    if not GITLAB_TOKEN:
        logger.error("GITLAB_TOKEN not set")
        return False

    # Detect repo root
    code, repo_root, _ = _run(["git", "rev-parse", "--show-toplevel"])
    if code != 0:
        logger.error("Not inside a git repository")
        return False
    repo_root = repo_root.strip()

    # Configure GitLab remote
    remote_url = REMOTE_URL_TEMPLATE.format(token=GITLAB_TOKEN)
    _run(["git", "remote", "remove", "gitlab"], cwd=repo_root)
    code, _, err = _run(["git", "remote", "add", "gitlab", remote_url], cwd=repo_root)
    if code != 0:
        logger.error(f"Failed to add GitLab remote: {err}")
        return False

    # Stage all changes
    code, _, err = _run(["git", "add", "-A"], cwd=repo_root)
    if code != 0:
        logger.error(f"git add failed: {err}")
        return False

    # Commit (skip if nothing staged)
    code, out, err = _run(
        ["git", "commit", "-m", commit_message,
         "--author", "Gold Blueprint Bot <bot@goldblueprint.local>"],
        cwd=repo_root,
    )
    if code != 0:
        if "nothing to commit" in out or "nothing to commit" in err:
            logger.info("Nothing to commit — already up to date")
            return True
        logger.error(f"git commit failed: {err}")
        return False

    logger.info(f"Committed: {commit_message}")

    # Push to GitLab
    code, out, err = _run(
        ["git", "push", "gitlab", f"HEAD:{branch}", "--force-with-lease"],
        cwd=repo_root,
    )
    if code != 0:
        logger.error(f"git push failed: {err}")
        return False

    logger.info(f"✓ Pushed to GitLab branch '{branch}'")
    return True


if __name__ == "__main__":
    msg = sys.argv[1] if len(sys.argv) > 1 else "feat: Gold Blueprint v5.0.0 update"
    branch = sys.argv[2] if len(sys.argv) > 2 else "main"
    success = push_to_gitlab(msg, branch)
    sys.exit(0 if success else 1)
