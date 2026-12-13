from fastapi import APIRouter, Depends

from access import current_user

from model_service import ModelServiceError, status, test_connection, test_tool_calling

router = APIRouter(prefix="/api/models", dependencies=[Depends(current_user)])


@router.get("/status")
def model_status():
    return status()


@router.post("/test")
def model_test():
    try:
        return test_connection()
    except ModelServiceError as exc:
        return {
            "success": False,
            "provider": "DeepSeek",
            "model": status().get("model", "deepseek-chat"),
            "latency_ms": None,
            "safe_error_code": exc.code,
            "http_status": exc.http_status,
            "message": exc.safe_message,
        }


@router.post("/test-tools")
def model_test_tools():
    try:
        return test_tool_calling()
    except ModelServiceError as exc:
        return {
            "success": False,
            "provider": "DeepSeek",
            "model": status().get("model", "deepseek-chat"),
            "latency_ms": None,
            "safe_error_code": exc.code,
            "http_status": exc.http_status,
            "message": exc.safe_message,
        }
