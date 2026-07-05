"""
gitlab_sync.py — GitLab Auto-Sync via REST API
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
يرفع الملفات إلى GitLab تلقائياً عبر GitLab REST API v4.

المتطلبات:
  GITLAB_ACCESS_TOKEN — Personal/Project Access Token في Replit Secrets
  GITLAB_PROJECT_ID   — معرف المشروع (83444012 افتراضياً)
  GITLAB_BRANCH       — الفرع (main افتراضياً)
"""

import os
import base64
import logging
import asyncio
import aiohttp
from pathlib import Path

logger = logging.getLogger('gitlab_sync')

GITLAB_BASE_URL  = "https://gitlab.com/api/v4"
GITLAB_PROJECT_ID = os.environ.get("GITLAB_PROJECT_ID", "83444012")
GITLAB_BRANCH    = os.environ.get("GITLAB_BRANCH", "main")


def _get_headers() -> dict:
    token = os.environ.get("GITLAB_ACCESS_TOKEN", "")
    return {
        "PRIVATE-TOKEN": token,
        "Content-Type":  "application/json",
    }


def _token_present() -> bool:
    return bool(os.environ.get("GITLAB_ACCESS_TOKEN", "").strip())


async def _file_exists(session: aiohttp.ClientSession, repo_path: str) -> bool:
    """تحقق ما إذا كان الملف موجوداً في المستودع."""
    encoded = repo_path.replace("/", "%2F")
    url = f"{GITLAB_BASE_URL}/projects/{GITLAB_PROJECT_ID}/repository/files/{encoded}"
    params = {"ref": GITLAB_BRANCH}
    async with session.get(url, params=params) as r:
        return r.status == 200


async def _push_file(
    session:    aiohttp.ClientSession,
    local_path: str,
    repo_path:  str,
    message:    str,
) -> bool:
    """يرفع ملفاً واحداً إلى GitLab (إنشاء أو تحديث)."""
    try:
        with open(local_path, "rb") as f:
            content = base64.b64encode(f.read()).decode()
    except Exception as e:
        logger.error(f"فشل قراءة {local_path}: {e}")
        return False

    encoded = repo_path.replace("/", "%2F")
    exists  = await _file_exists(session, repo_path)

    url    = f"{GITLAB_BASE_URL}/projects/{GITLAB_PROJECT_ID}/repository/files/{encoded}"
    method = session.put if exists else session.post

    payload = {
        "branch":         GITLAB_BRANCH,
        "commit_message": message,
        "content":        content,
        "encoding":       "base64",
    }

    async with method(url, json=payload) as r:
        if r.status in (200, 201):
            return True
        err = await r.text()
        logger.error(f"فشل رفع {repo_path}: HTTP {r.status} — {err[:200]}")
        return False


async def push_files_async(files: dict[str, str], commit_message: str = "تحديث تلقائي") -> dict:
    """
    يرفع مجموعة ملفات إلى GitLab بشكل متسلسل.

    المعاملات:
      files          — قاموس {مسار_محلي: مسار_في_المستودع}
      commit_message — رسالة الـ commit
    """
    if not _token_present():
        return {"success": False, "error": "GITLAB_ACCESS_TOKEN غير موجود في Secrets"}

    results = {"success": True, "pushed": [], "failed": []}

    async with aiohttp.ClientSession(headers=_get_headers()) as session:
        for local, repo in files.items():
            ok = await _push_file(session, local, repo, commit_message)
            if ok:
                results["pushed"].append(repo)
                logger.info(f"✅ GitLab ← {repo}")
            else:
                results["failed"].append(repo)
                results["success"] = False

    return results


def sync_to_gitlab(commit_message: str = "تحديث تلقائي من Replit") -> bool:
    """
    يرفع جميع ملفات python-brain وملفات الجذر إلى GitLab.
    استدعِ هذه الدالة بعد أي تعديل على الكود.
    """
    if not _token_present():
        logger.warning("GITLAB_ACCESS_TOKEN غير موجود — تخطي الرفع إلى GitLab")
        return False

    root_dir  = Path(__file__).parent.parent
    brain_dir = Path(__file__).parent
    files: dict[str, str] = {}

    # ملفات python-brain
    for f in brain_dir.rglob("*.py"):
        if "__pycache__" in str(f):
            continue
        rel = f.relative_to(root_dir)
        files[str(f)] = str(rel).replace("\\", "/")

    # ملفات الجذر المهمة
    for name in [
        "requirements.txt", "pyproject.toml",
        "watchdog.py", "status.py",
        "README.md", "CHANGELOG.md",
    ]:
        p = root_dir / name
        if p.exists():
            files[str(p)] = name

    if not files:
        logger.warning("لا توجد ملفات للرفع")
        return False

    logger.info(f"رفع {len(files)} ملف إلى GitLab (project={GITLAB_PROJECT_ID}, branch={GITLAB_BRANCH})…")

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(asyncio.run, push_files_async(files, commit_message))
                result = future.result(timeout=300)
        else:
            result = loop.run_until_complete(push_files_async(files, commit_message))
    except Exception as e:
        logger.error(f"خطأ في رفع الملفات إلى GitLab: {e}")
        return False

    pushed = result.get("pushed", [])
    failed = result.get("failed", [])

    if pushed:
        logger.info(f"✅ تم رفع {len(pushed)} ملف إلى GitLab")
    if failed:
        logger.warning(f"⚠️  فشل رفع {len(failed)} ملف: {failed}")

    return result.get("success", False)


async def get_project_info() -> dict:
    """يُعيد معلومات المشروع من GitLab."""
    if not _token_present():
        return {"error": "GITLAB_ACCESS_TOKEN غير موجود"}
    async with aiohttp.ClientSession(headers=_get_headers()) as session:
        url = f"{GITLAB_BASE_URL}/projects/{GITLAB_PROJECT_ID}"
        async with session.get(url) as r:
            if r.status == 200:
                d = await r.json()
                return {
                    "name":            d.get("name"),
                    "full_path":       d.get("path_with_namespace"),
                    "default_branch":  d.get("default_branch"),
                    "last_activity":   d.get("last_activity_at"),
                    "visibility":      d.get("visibility"),
                }
            return {"error": f"HTTP {r.status}"}
