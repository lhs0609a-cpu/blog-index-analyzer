"""Dedicated, lightweight post watch process; independent of CPU-heavy cron tasks."""
import asyncio
import logging
import os
import sys

logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format='%(asctime)s %(name)s %(levelname)s %(message)s')


async def main():
    from database import post_watch_db as db
    from services.citation_radar import run_loop as citation_radar_loop
    from services.post_watch_scheduler import post_watch_scheduler, is_enabled
    # AI 인용 레이더도 가벼운 HTTP 조회라 이 프로세스를 같이 쓴다. 새 글 감시와 따로 켜고 끈다.
    radar = asyncio.create_task(citation_radar_loop())
    if not is_enabled():
        logging.warning('[post-watch] dedicated worker disabled')
        await radar
        return
    db.init_post_watch_db()
    logging.warning('[post-watch] dedicated worker pid=%s', os.getpid())
    post_watch_scheduler.start()
    try:
        await asyncio.Event().wait()
    finally:
        post_watch_scheduler.stop()


if __name__ == '__main__':
    asyncio.run(main())
