"""Cursor-based archive reads, and bounded complete-turn context reads."""
def page(conn, session, before=None, limit=30):
    rows=conn.execute("""SELECT id, sequence_no, created_at, role, body AS text, run_id
      FROM messages WHERE session_id=? AND (? IS NULL OR sequence_no<?)
      ORDER BY sequence_no DESC LIMIT ?""",(session,before,before,limit+1)).fetchall()
    has_more=len(rows)>limit
    items=[dict(r) for r in reversed(rows[:limit])]
    return {"items":items,"next_before":items[0]["sequence_no"] if has_more else None}

def history(conn,session,before,after=0,limit=1000):
    rows=conn.execute("""SELECT m.role,m.body AS content,m.run_id,m.sequence_no FROM messages m JOIN runs r ON r.id=m.run_id
      WHERE m.session_id=? AND m.sequence_no<? AND m.sequence_no>? AND r.status='succeeded'
      AND r.name='general_qa' AND r.reason NOT IN ('PROFILE_UPDATED','HISTORY_RETRIEVED')
      ORDER BY m.sequence_no DESC LIMIT ?""",(session,before,after,limit)).fetchall()
    return [dict(row) for row in reversed(rows)]
