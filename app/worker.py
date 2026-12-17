import logging
import time
from datetime import timedelta
from sqlalchemy import select, update, or_, and_
from app.db import Session, now
from app.models import Job, Search, SearchResult, LoginSession, PasswordReset
from sqlalchemy import delete
from app.config import RETENTION_DAYS
from app.search import rebuild

log = logging.getLogger("worker")
LEASE = 120

def run_one():
    with Session() as db:
        t=now()
        eligible=or_(and_(Job.status=="pending",Job.next_attempt_at<=t),and_(Job.status=="running",Job.locked_until<=t))
        candidate=db.scalar(select(Job.id).where(eligible).order_by(Job.id).limit(1).with_for_update(skip_locked=True))
        if candidate is None: return False
        claimed=db.execute(update(Job).where(Job.id==candidate,eligible).values(status="running",locked_until=t+timedelta(seconds=LEASE),attempts=Job.attempts+1))
        if not claimed.rowcount:
            db.rollback()
            return False
        db.commit()
    with Session() as db:
        job=db.get(Job,candidate)
        if not job: return True
        try:
            search=db.get(Search,job.search_id)
            if search and search.version==job.criteria_version:
                rebuild(db,search)
            job.status="done"
            job.error_code="source_disabled"
            job.locked_until=None
            db.commit()
            log.info("job=%s status=done source=disabled",candidate)
        except Exception:
            db.rollback()
            job=db.get(Job,candidate)
            if job:
                job.status="failed" if job.attempts>=3 else "pending"
                job.error_code="rebuild_failed"
                job.next_attempt_at=now()+timedelta(seconds=30*job.attempts)
                job.locked_until=None
                db.commit()
            log.exception("job=%s status=error",candidate)
    return True

def cleanup():
    cutoff=now()-timedelta(days=max(1,RETENTION_DAYS))
    with Session() as db:
        from sqlalchemy import exists
        active=exists(select(Search.id).where(Search.id==SearchResult.search_id, Search.version==SearchResult.criteria_version))
        db.execute(delete(SearchResult).where(SearchResult.matched_at<cutoff, ~active))
        db.execute(delete(LoginSession).where(LoginSession.expires_at<cutoff))
        db.execute(delete(PasswordReset).where(PasswordReset.expires_at<cutoff))
        db.commit()

def main():
    logging.basicConfig(level=logging.INFO)
    next_cleanup=0
    while True:
        try:
            if time.monotonic()>=next_cleanup:
                cleanup()
                next_cleanup=time.monotonic()+3600
            if not run_one(): time.sleep(2)
        except Exception:
            log.exception("Worker iteration failed")
            time.sleep(5)

if __name__=="__main__": main()
