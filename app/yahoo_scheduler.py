from apscheduler.schedulers.background import BackgroundScheduler

from app.yahoo_sync import sync_configured_yahoo_symbols


def create_yahoo_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="Asia/Manila")
    scheduler.add_job(
        sync_configured_yahoo_symbols,
        trigger="cron",
        day_of_week="mon-sat",
        hour=6,
        minute=0,
        id="yahoo-daily-incremental",
        kwargs={"full_refresh": False},
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
        replace_existing=True,
    )
    scheduler.add_job(
        sync_configured_yahoo_symbols,
        trigger="cron",
        day_of_week="sat",
        hour=6,
        minute=30,
        id="yahoo-weekly-full-refresh",
        kwargs={"full_refresh": True},
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
        replace_existing=True,
    )
    return scheduler
