from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.routers import plans, subscriptions, users

app = FastAPI(title="BillBox Subscription Service", version="0.1.0")

app.include_router(users.router)
app.include_router(plans.router)
app.include_router(subscriptions.router)


# FastAPI returns 422 for invalid request bodies by default; we return 400 "bad input" instead.
@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": jsonable_encoder(exc.errors())},
    )


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
