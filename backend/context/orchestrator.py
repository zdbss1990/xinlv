"""Declare and assemble only the context required by the ordinary Q&A path."""
import os
import json
from memory.conversation import history
from memory.summary import load

def conversation_context(conn,session,before):
    summary=load(conn,session,before)
    try:
        limit=int(os.getenv("XINGLV_MODEL_INPUT_BYTES","10000"))
    except ValueError:
        limit=0
    if summary and len(json.dumps(summary["body"],ensure_ascii=False).encode())+300>limit//4:
        summary=None
    return history(conn,session,before,after=summary["through_seq"] if summary else 0), summary["body"] if summary else None
