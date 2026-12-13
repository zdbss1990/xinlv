"""Retain the event archive; compact only a proven settled prefix."""
import json

def get_snapshot(conn,user_id,key):
    return conn.execute("SELECT * FROM memory_snapshots WHERE user_id=? AND preference_key=?",(user_id,key)).fetchone()

def maybe_snapshot(conn,user_id,key,seq,value,message_id,threshold=100, current_message=None):
    prior=get_snapshot(conn,user_id,key)
    floor=prior["through_seq"] if prior else 0
    count=conn.execute("SELECT count(*) FROM memory_events WHERE user_id=? AND preference_key=? AND event_seq>?",(user_id,key,floor)).fetchone()[0]
    if count<threshold:
        return False
    # A paused/queued/running request can still extract a preference. Current
    # transaction's own message has applied this field; exclude only that exact message.
    pending=conn.execute("""SELECT 1 FROM messages m JOIN sessions s ON s.id=m.session_id
        JOIN runs r ON r.id=m.run_id WHERE s.owner_user_id=? AND m.profile_intent_seq<=?
        AND r.status IN ('queued','running','paused','waiting_input','needs_input')
        AND (? IS NULL OR m.id<>?) LIMIT 1""",(user_id,seq,current_message,current_message)).fetchone()
    if pending:
        return False
    conn.execute("""INSERT INTO memory_snapshots VALUES(?,?,?,?,?) ON CONFLICT(user_id,preference_key)
       DO UPDATE SET through_seq=excluded.through_seq,value_json=excluded.value_json,source_message_id=excluded.source_message_id""",
       (user_id,key,seq,json.dumps(value,ensure_ascii=False) if value is not None else None,message_id))
    return True
