"""
사용자 알림 발송 — 알림창과 메일, 두 곳에 실제로 전달한다.

예전 순위 알림은 notifications 테이블에 행만 쌓고 끝이었다. 알림창은 어느 화면에도
없었고 메일을 부르는 코드도 없어서, 유료로 판 기능이 아무에게도 닿지 않았다.
그래서 이 모듈은 무엇이 전달됐는지 돌려주고, 메일 실패를 로그에 남긴다.
"""
import html
import logging
from typing import Dict, List, Optional

from config import get_settings
from database.notification_db import get_notification_db
from services.mailer import send_mail

logger = logging.getLogger(__name__)


def _site_url() -> str:
    origins = get_settings().cors_origins_list
    return (origins[0] if origins else "https://www.blrank.co.kr").rstrip("/")


def _render(title: str, intro: str, lines: List[str], url: str, footnote: str) -> tuple:
    settings_url = f"{_site_url()}/settings/notifications"
    text = "\n".join([title, "", intro, "", *[f"- {x}" for x in lines], "", url, "",
                      footnote, f"알림 끄기: {settings_url}"])
    e = html.escape
    items = "".join(f'<li style="margin:0 0 8px">{e(x)}</li>' for x in lines)
    body = (
        '<div style="font-family:system-ui,-apple-system,sans-serif;max-width:520px;color:#222">'
        f'<h2 style="margin:0 0 12px;font-size:18px">{e(title)}</h2>'
        f'<p style="line-height:1.6;color:#444">{e(intro)}</p>'
        f'<ul style="padding-left:18px;line-height:1.6">{items}</ul>'
        f'<p style="margin:24px 0"><a href="{e(url)}" style="display:inline-block;padding:12px 20px;'
        'background:#0064FF;color:#fff;border-radius:10px;text-decoration:none;font-weight:600">'
        '자세히 보기</a></p>'
        f'<p style="color:#777;font-size:13px;line-height:1.6">{e(footnote)}<br>'
        f'<a href="{e(settings_url)}" style="color:#777">알림 끄기</a></p></div>'
    )
    return text, body


def send_alert(user_id: int, *, kind: str, title: str, intro: str, lines: List[str],
               path: str, footnote: str = "", data: Optional[Dict] = None) -> Dict[str, bool]:
    """동기 함수(SMTP). 이벤트루프에서는 asyncio.to_thread 로 부른다."""
    ndb = get_notification_db()
    prefs = ndb.get_user_settings(str(user_id))
    result = {"in_app": False, "email": False}

    if prefs.get("in_app_enabled", 1):
        ndb.create_notification(
            user_id=str(user_id), notification_type="in_app", category="alert",
            title=title, message=" · ".join(lines[:3]) or intro,
            data={"kind": kind, "url": path, **(data or {})},
        )
        result["in_app"] = True

    if prefs.get("email_enabled", 1):
        from database.user_db import get_user_db
        user = get_user_db().get_user_by_id(user_id)
        if user and user.get("email") and user.get("is_active"):
            text, body = _render(title, intro, lines, _site_url() + path, footnote)
            result["email"] = send_mail(user["email"], f"[블스피] {title}", text, body)
            ndb.log_notification(None, str(user_id), "email",
                                 "sent" if result["email"] else "failed", metadata={"kind": kind})
    return result
