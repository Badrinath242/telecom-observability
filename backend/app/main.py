from fastapi import FastAPI, status

from models.object_models import TelecomEvent

app = FastAPI(
    title="Telecom Observability Ingestion API",
    version="1.0.0"
)

@app.get("/health", status_code=status.HTTP_200_OK)
def health_check():
    return {"status": "healthy"}

@app.post("/events", status_code=status.HTTP_201_CREATED)
def ingest_event(event: TelecomEvent):
    # FastAPI automatically validates the JSON payload against TelecomEvent.
    # Invalid payloads automatically return HTTP 422 Unprocessable Entity with error details.
    print("Event recieved --> ", event)
    return {
        "status": "ingested",
        "tower_id": event.tower_id,
        "timestamp": event.timestamp
    }
